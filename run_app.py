"""
Single-command launcher for the Faculty Substitution & Duty Allocation System.
Runs both FastAPI backend (port 8000) and Vite frontend (port 3000).
"""
import subprocess
import sys
import os
import time
import signal

def main():
    root_dir = os.path.dirname(os.path.abspath(__file__))
    backend_dir = os.path.join(root_dir, "backend")
    frontend_dir = os.path.join(root_dir, "frontend")

    backend_port = os.getenv("PORT", "8000")
    frontend_port = os.getenv("FRONTEND_PORT", "3000")

    print("==================================================================")
    print("  FACULTY SUBSTITUTION & DUTY ALLOCATION SYSTEM")
    print("  The Apollo University")
    print("==================================================================")
    print(f"1. Starting FastAPI Backend on http://localhost:{backend_port}...")
    backend_process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", backend_port, "--reload"],
        cwd=backend_dir
    )

    time.sleep(1.5)

    print(f"2. Starting Next.js Frontend on http://localhost:{frontend_port}...")
    frontend_process = subprocess.Popen(
        ["npm", "run", "dev", "--", "-p", frontend_port],
        cwd=frontend_dir,
        shell=True
    )

    print("\n------------------------------------------------------------------")
    print("  System is running!")
    print(f"  - Frontend: http://localhost:{frontend_port}")
    print(f"  - Backend API: http://localhost:{backend_port}/api/v1")
    print(f"  - Swagger Docs: http://localhost:{backend_port}/docs")
    print("------------------------------------------------------------------")
    print("Press Ctrl+C anytime to stop both servers cleanly.\n")

    try:
        while True:
            time.sleep(0.5)
            if backend_process.poll() is not None and frontend_process.poll() is not None:
                break
    except KeyboardInterrupt:
        print("\nStopping services...")
        try:
            backend_process.terminate()
        except Exception:
            pass
        try:
            if sys.platform == "win32":
                subprocess.run(f"taskkill /F /T /PID {frontend_process.pid}", shell=True, capture_output=True)
            else:
                frontend_process.terminate()
        except Exception:
            pass
        print("All services stopped.")

if __name__ == "__main__":
    main()
