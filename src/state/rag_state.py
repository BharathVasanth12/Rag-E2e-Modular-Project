from typing import List, TypedDict

from langchain_core.documents import Document


class RAGState(TypedDict, total=False):
    """Shared LangGraph state for retrieve-then-generate flows."""

    question: str
    retrieved_documents: List[Document]
    answer: str
