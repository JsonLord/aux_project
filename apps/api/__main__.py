"""
python -m apps.api
"""
import uvicorn
from aux_env.settings import get_settings

if __name__ == "__main__":
    s = get_settings()
    uvicorn.run(
        "apps.api.app:app",
        host=s.host,
        port=s.port,
        reload=s.reload,
    )
