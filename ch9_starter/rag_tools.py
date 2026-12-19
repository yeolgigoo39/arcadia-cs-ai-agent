"""운영정책의 조항 분할과 검색을 담당한다."""
from functools import lru_cache
from pathlib import Path
import re

from dotenv import load_dotenv
from langchain.tools import tool
from langchain_community.document_loaders import PyMuPDFLoader, TextLoader
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings

import config


def split_articles(docs):
    """조항 번호(1.1 등)부터 다음 조항 전까지 보존. 페이지 경계도 이어 붙임."""
    text = ""
    spans = []
    for d in docs:
        start = len(text)
        text += d.page_content + "\n"
        spans.append((start, len(text), d.metadata))
    starts = list(re.finditer(r"(?m)^\s*(\d+\.\d+)\s+", text))
    if not starts:
        raise ValueError("조항 번호를 찾지 못함. '1.1 조항 이름: 내용' 형식으로 문서를 작성하세요.")
    result = []
    for i, m in enumerate(starts):
        end = starts[i+1].start() if i+1 < len(starts) else len(text)
        content = text[m.start():end].strip()
        # 다음 장 제목은 조항 내용이 아니므로 제거
        content = re.split(r"(?m)^제\d+장\s", content)[0].strip()
        meta = next(dict(md) for a, b, md in spans if a <= m.start() < b)
        meta["article"] = m.group(1)
        result.append(Document(page_content=content, metadata=meta))
    return result


@lru_cache(maxsize=1)
def load_policy_articles():
    load_dotenv(config.ROOT / ".env")
    path = str(config.DOC_FILE)
    docs = (PyMuPDFLoader(path).load() if Path(path).suffix.lower() == ".pdf"
            else TextLoader(path, encoding="utf-8").load())
    if not docs or not any(d.page_content.strip() for d in docs):
        raise ValueError("문서 내용이 비어 있음. PDF 페이지 수·텍스트를 확인하세요.")
    return split_articles(docs)


@lru_cache(maxsize=1)
def build_store():
    # 최초 검색 시 인덱싱한다. 프로세스 종료 시 인덱스는 사라진다.
    chunks = load_policy_articles()
    return InMemoryVectorStore.from_documents(
        chunks, embedding=GoogleGenerativeAIEmbeddings(model=config.EMBED_MODEL, **config.google_model_options())
    )


def format_policy_documents(found):
    parts = []
    for d in found:
        name = Path(d.metadata.get("source", str(config.DOC_FILE))).stem
        page = f" {d.metadata['page'] + 1}쪽" if "page" in d.metadata else ""
        parts.append(f"[{name}{page}] {d.page_content}")
    return "\n\n".join(parts) or "검색 결과 없음"


def search_policy_text(query: str) -> str:
    """검색 결과에 문서명, 페이지와 조항 본문을 포함한다."""
    return format_policy_documents(build_store().similarity_search(query, k=config.TOP_K))


def get_policy_article(article: str) -> str:
    """필수 조항이 누락되면 PDF의 조항 번호로 원문을 보완한다."""
    return format_policy_documents([d for d in load_policy_articles() if d.metadata.get("article") == article])


@tool
def search_policy(query: str) -> str:
    """아르카디아 온라인 운영정책에서 채팅 제한 소명과 결제 환불 조항을 검색한다."""
    return search_policy_text(query)
