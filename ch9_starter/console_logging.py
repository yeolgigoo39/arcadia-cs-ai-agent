"""시연 콘솔에서 외부 라이브러리의 정보 로그를 줄인다."""
import logging


def configure_library_logging():
    logging.basicConfig(level=logging.WARNING)
    for name in ("httpx", "httpcore", "google_genai", "google", "mcp", "langchain",
                 "langchain_google_genai", "langchain_mcp_adapters"):
        logging.getLogger(name).setLevel(logging.WARNING)
