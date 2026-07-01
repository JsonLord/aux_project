"""
Simple in-memory rate limiting middleware for FastAPI.
"""
import time
from collections import defaultdict
from fastapi import Request, HTTPException, status
from starlette.middleware.base import BaseHTTPMiddleware

class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        requests_per_minute: int = 60
    ):
        super().__init__(app)
        self.requests_per_minute = requests_per_minute
        self.visitor_requests = defaultdict(list)

    async def dispatch(self, request: Request, call_next):
        # Use client IP or API key for identification
        client_id = request.headers.get("X-API-Key") or request.client.host

        # Current time in seconds
        now = time.time()

        # Clean up old requests
        self.visitor_requests[client_id] = [
            req_time for req_time in self.visitor_requests[client_id]
            if now - req_time < 60
        ]

        if len(self.visitor_requests[client_id]) >= self.requests_per_minute:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Max 60 requests per minute."
            )

        self.visitor_requests[client_id].append(now)

        response = await call_next(request)
        return response
