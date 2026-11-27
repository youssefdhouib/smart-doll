"""Entry point: builds the FastAPI app and wires engines into the core.

The ONLY place that knows which concrete engines are used (composition root).
Run: uvicorn doll_server.main:app --reload
"""
