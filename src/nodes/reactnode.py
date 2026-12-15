from typing import List, Optional

from langchain.agents import create_agent
from langchain_community.tools import WikipediaQueryRun
from langchain_community.utilities import WikipediaAPIWrapper
from langchain_core.documents import Document
from langchain_core.messages import HumanMessage
from langchain_core.tools import Tool

from src.state.rag_state import RAGState


class ReactNode:
    """ReAct-style generation with retriever and Wikipedia tools."""

    def __init__(self, retriever, llm) -> None:
        if retriever is None:
            raise ValueError("Retriever is required")
        if llm is None:
            raise ValueError("LLM is required")
        self.retriever = retriever
        self.llm = llm
        self._agent = None

    def retrieve_documents(self, state: RAGState) -> RAGState:
        question = state.get("question")
        if not question:
            raise ValueError("Question is required")
        documents = self.retriever.invoke(question)
        return {"retrieved_documents": documents}

    def _build_tools(self) -> List[Tool]:
        def retriever_tools_fn(query: str) -> str:
            docs = self.retriever.invoke(query)
            if not docs:
                return "No documents found in the knowledge base."
            return "\n\n".join(doc.page_content for doc in docs)

        def wikipedia_tools_fn(query: str) -> str:
            return WikipediaQueryRun(api_wrapper=WikipediaAPIWrapper()).run(query)

        return [
            Tool(
                name="retriever",
                func=retriever_tools_fn,
                description="Search user-provided documents. Prefer this for questions about the ingested corpus.",
            ),
            Tool(
                name="wikipedia",
                func=wikipedia_tools_fn,
                description="Search Wikipedia for general knowledge not covered by the ingested documents.",
            ),
        ]

    def _build_system_prompt(self) -> str:
        return (
            "You are a careful research assistant. "
            "Prefer the retriever for user-provided documents. "
            "Use Wikipedia only for general knowledge that is missing from the corpus. "
            "Return a clear final answer, then list the sources you used."
        )

    def _build_agent(self) -> None:
        self._agent = create_agent(
            model=self.llm,
            tools=self._build_tools(),
            system_prompt=self._build_system_prompt(),
        )

    def generate_answer(self, state: RAGState) -> RAGState:
        if self._agent is None:
            self._build_agent()

        question = state.get("question") or ""
        documents: List[Document] = state.get("retrieved_documents") or []
        context = "\n\n".join(doc.page_content for doc in documents)
        user_message = question
        if context:
            user_message = (
                f"Question: {question}\n\n"
                f"Retrieved context from the knowledge base:\n{context}"
            )

        result = self._agent.invoke({"messages": [HumanMessage(content=user_message)]})
        messages = result.get("messages", [])
        answer: Optional[str] = None
        if messages:
            answer = getattr(messages[-1], "content", None)
        return {"answer": answer or "No answer found"}
