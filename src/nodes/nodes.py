from langchain_core.retrievers import BaseRetriever

from src.state.rag_state import RAGState


class RAGNodes:
    """Classic retrieve-then-generate nodes."""

    def __init__(self, retriever: object, llm: object) -> None:
        if retriever is None:
            raise ValueError("Retriever is required")
        if llm is None:
            raise ValueError("LLM is required")
        self.retriever = retriever
        self.llm = llm

    def retrieve_documents(self, state: RAGState) -> RAGState:
        question = state.get("question")
        if not question:
            raise ValueError("Question is required")
        documents = self.retriever.invoke(question)
        return {"retrieved_documents": documents}

    def generate_answer(self, state: RAGState) -> RAGState:
        question = state.get("question") or ""
        documents = state.get("retrieved_documents") or []
        context = "\n\n".join(doc.page_content for doc in documents) or "No context retrieved."
        prompt = (
            "Answer the question using only the provided context. "
            "If the context is insufficient, say so clearly.\n\n"
            f"Question: {question}\n\n"
            f"Context:\n{context}"
        )
        response = self.llm.invoke(prompt)
        answer = getattr(response, "content", None) or str(response)
        return {"answer": answer}
