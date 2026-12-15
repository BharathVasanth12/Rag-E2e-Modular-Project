from typing import Literal

from langchain_core.retrievers import BaseRetriever
from langgraph.graph import END, START, StateGraph

from src.nodes.nodes import RAGNodes
from src.nodes.reactnode import ReactNode
from src.state.rag_state import RAGState


class GraphBuilder:
    """Compile and run the RAG LangGraph workflow."""

    def __init__(
        self,
        retriever: BaseRetriever,
        llm,
        mode: Literal["rag", "react"] = "rag",
    ) -> None:
        if retriever is None:
            raise ValueError("Retriever is required")
        if llm is None:
            raise ValueError("LLM is required")
        self.retriever = retriever
        self.llm = llm
        self.mode = mode
        self.nodes = ReactNode(retriever, llm) if mode == "react" else RAGNodes(retriever, llm)
        self.graph = None

    def build_graph(self):
        builder = StateGraph(RAGState)
        builder.add_node("retrieve", self.nodes.retrieve_documents)
        builder.add_node("generate", self.nodes.generate_answer)
        builder.add_edge(START, "retrieve")
        builder.add_edge("retrieve", "generate")
        builder.add_edge("generate", END)
        self.graph = builder.compile()
        return self.graph

    def invoke(self, question: str) -> RAGState:
        if not question or not question.strip():
            raise ValueError("Question is required")
        if self.graph is None:
            self.build_graph()
        return self.graph.invoke(
            {
                "question": question.strip(),
                "retrieved_documents": [],
                "answer": "",
            }
        )

    def run_graph(self, question: str) -> str:
        result = self.invoke(question)
        return result.get("answer") or ""
