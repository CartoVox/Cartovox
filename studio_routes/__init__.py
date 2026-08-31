"""Typed route adapters for Atlas Studio's local HTTP server.

`studio.py` remains the compatible server/bootstrap entrypoint.  Modules in
this package validate one route family, delegate to world services, and return
transport-neutral results for the handler to serialize.
"""

from studio_routes.parsers import JsonResponse, RequestValidationError

__all__ = ["JsonResponse", "RequestValidationError"]
