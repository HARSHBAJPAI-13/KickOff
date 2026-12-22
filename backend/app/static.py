"""Serve the built React app from the same server (used in production).

In development, Vite serves the frontend and proxies /api to this backend.
In production there is one server: it answers /api/* itself and serves the
files from frontend/dist for everything else. Unknown pages return index.html
so React Router can handle links like /standings/PL when the page is reloaded.
"""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


def mount_frontend(app: FastAPI, dist: Path) -> bool:
    """Add the frontend routes. Returns False (and does nothing) if dist is not built."""
    dist = dist.resolve()
    index = dist / "index.html"
    if not index.is_file():
        return False

    if (dist / "assets").is_dir():
        # Vite puts a hash in these file names, so browsers may cache them for a long time
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found")  # a wrong API URL must not return the web page
        if path:
            target = (dist / path).resolve()
            if dist in target.parents and target.is_file():  # never leave the dist folder
                return FileResponse(target)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return True