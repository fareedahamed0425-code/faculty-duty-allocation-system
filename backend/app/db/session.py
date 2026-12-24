import ipaddress
import json
import logging
import socket
import urllib.parse
import urllib.request
from typing import Optional

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import sessionmaker, declarative_base
from app.core.config import settings

logger = logging.getLogger(__name__)

_DOH_ENDPOINTS = (
    "https://dns.google/resolve?name={host}&type=A",
    "https://cloudflare-dns.com/dns-query?name={host}&type=A",
)


def _resolve_ipv4_via_doh(hostname: str, timeout: float = 3.0) -> Optional[str]:
    """Resolve an IPv4 A record via DNS-over-HTTPS when local OS DNS fails."""
    encoded_host = urllib.parse.quote(hostname, safe="")
    for template in _DOH_ENDPOINTS:
        url = template.format(host=encoded_host)
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/dns-json",
                "User-Agent": "apollo-scheduler/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            for answer in payload.get("Answer") or ():
                if answer.get("type") == 1 and answer.get("data"):
                    ip = str(ipaddress.IPv4Address(answer["data"].strip()))
                    return ip
        except Exception as exc:
            logger.debug("DoH lookup failed for %s via %s: %s", hostname, url, exc)
    return None


def _build_pg_connect_args(database_url: str) -> dict:
    """Provide a DoH-resolved hostaddr fallback when OS DNS cannot resolve the DB host."""
    try:
        parsed = make_url(database_url)
    except Exception:
        return {}

    host = parsed.host
    if not host or parsed.query.get("hostaddr"):
        return {}

    try:
        ipaddress.ip_address(host)
        return {}
    except ValueError:
        pass

    port = parsed.port or 5432
    try:
        socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        return {}
    except OSError:
        resolved_ip = _resolve_ipv4_via_doh(host)
        if resolved_ip:
            logger.info("Resolved %s to %s via DoH fallback", host, resolved_ip)
            return {"hostaddr": resolved_ip}
        logger.warning("Failed to resolve DB host %s via OS DNS and DoH", host)
        return {}


# pool_pre_ping=True makes SQLAlchemy test every connection before use.
# If PostgreSQL closed it (idle timeout, restart, etc.) it discards the stale
# connection and checks out a fresh one — preventing "server closed the
# connection unexpectedly" errors from ever reaching the API layer.
_is_sqlite = "sqlite" in settings.DATABASE_URL

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=_build_pg_connect_args(settings.DATABASE_URL),
    pool_pre_ping=True,           # auto-reconnect on stale connections
    pool_recycle=1800,            # recycle connections every 30 min
    pool_size=10,                 # keep up to 10 connections in pool
    max_overflow=20,              # allow 20 extra connections under load
    echo=False
) if not _is_sqlite else create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
