import os
from pathlib import Path

import streamlit as st

from src.config import MODELS, Config
from src.document_ingestion.document_processor import DocumentProcessor
from src.graph_builder.graph_builder import GraphBuilder
from src.vectore_store.vectorstore import VectorStore

os.environ.setdefault("USER_AGENT", "rag-e2e-project/0.1")

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
INDEX_DIR = DATA_DIR / "vectorstore"

st.set_page_config(
    page_title="Atelier RAG",
    page_icon="◎",
    layout="wide",
    initial_sidebar_state="expanded",
)

CUSTOM_CSS = """
<style>
@import url("https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,650&family=Outfit:wght@300;400;500;600&display=swap");

html, body, [class*="css"]  {
    font-family: "Outfit", sans-serif;
}

.stApp {
    background:
        radial-gradient(1200px 500px at 12% -10%, rgba(212, 160, 86, 0.16), transparent 50%),
        radial-gradient(900px 420px at 110% 8%, rgba(90, 156, 148, 0.14), transparent 45%),
        #0c0f14;
    color: #efe8dc;
}

#MainMenu, footer, header {visibility: hidden;}
[data-testid="stToolbar"] {display: none;}

.hero {
    padding: 0.4rem 0 1.4rem 0;
    border-bottom: 1px solid rgba(239, 232, 220, 0.08);
    margin-bottom: 1.4rem;
}
.hero-kicker {
    letter-spacing: 0.28em;
    text-transform: uppercase;
    font-size: 0.72rem;
    color: #d4a056;
    margin-bottom: 0.45rem;
}
.hero h1 {
    font-family: "Fraunces", serif;
    font-weight: 650;
    font-size: 2.55rem;
    line-height: 1.1;
    margin: 0 0 0.55rem 0;
    color: #f7f1e6;
}
.hero p {
    max-width: 46rem;
    color: #b7b0a4;
    font-size: 1.02rem;
    margin: 0;
}

.panel {
    background: rgba(22, 27, 34, 0.86);
    border: 1px solid rgba(239, 232, 220, 0.08);
    border-radius: 22px;
    padding: 1.1rem 1.15rem 1.2rem 1.15rem;
    box-shadow: 0 18px 40px rgba(0, 0, 0, 0.22);
}

.stat-card {
    background: #12171e;
    border: 1px solid rgba(239, 232, 220, 0.07);
    border-radius: 16px;
    padding: 0.9rem 1rem;
}
.stat-card .label {
    color: #9b9488;
    font-size: 0.75rem;
    letter-spacing: 0.12em;
    text-transform: uppercase;
}
.stat-card .value {
    font-family: "Fraunces", serif;
    font-size: 1.45rem;
    color: #f3eadb;
    margin-top: 0.2rem;
}

.source-chip {
    display: inline-block;
    margin: 0.2rem 0.35rem 0.2rem 0;
    padding: 0.22rem 0.6rem;
    border-radius: 999px;
    background: rgba(212, 160, 86, 0.12);
    color: #e8c48a;
    font-size: 0.78rem;
}

div[data-testid="stChatMessage"] {
    background: rgba(18, 23, 30, 0.7);
    border: 1px solid rgba(239, 232, 220, 0.06);
    border-radius: 18px;
}

[data-testid="stSidebar"] {
    background: #10141a;
    border-right: 1px solid rgba(239, 232, 220, 0.06);
}

.stButton>button {
    border-radius: 999px;
    font-weight: 600;
    letter-spacing: 0.02em;
}

.stButton>button[kind="primary"] {
    background: linear-gradient(135deg, #d4a056, #b97b32);
    color: #1a140c;
    border: 0;
}

.empty-state {
    text-align: center;
    padding: 2.4rem 1rem;
    color: #b7b0a4;
}
.empty-state h3 {
    font-family: "Fraunces", serif;
    color: #f3eadb;
    margin-bottom: 0.4rem;
}
</style>
"""


def init_state() -> None:
    defaults = {
        "config": None,
        "llm": None,
        "pipeline": None,
        "messages": [],
        "chunk_count": 0,
        "source_names": [],
        "ingest_warnings": [],
        "settings_ready": False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def source_label(doc) -> str:
    metadata = getattr(doc, "metadata", {}) or {}
    raw = str(metadata.get("source") or metadata.get("title") or "Document")
    path = Path(raw)
    return path.name if path.name else raw


def apply_settings(config: Config) -> None:
    st.session_state.config = config
    st.session_state.llm = None
    st.session_state.settings_ready = True
    st.session_state.messages = []
    ingest_data_folder()


def _source_fingerprint(sources: list[str]) -> list[str]:
    fingerprint = []
    for source in sources:
        if source.startswith(("http://", "https://")):
            fingerprint.append(source)
            continue
        path = Path(source)
        if path.exists():
            stats = path.stat()
            fingerprint.append(f"{source}:{stats.st_mtime_ns}:{stats.st_size}")
        else:
            fingerprint.append(source)
    return fingerprint


def ingest_data_folder() -> None:
    config: Config = st.session_state.config
    if config is None:
        raise ValueError("Model settings are required before reading the data folder.")

    processor = DocumentProcessor()
    data_files = [path for path in sorted(DATA_DIR.iterdir()) if path.is_file()]
    k = st.session_state.get("top_k", 4)
    mode = st.session_state.get("agent_mode", "rag")
    store = VectorStore(config, persist_dir=INDEX_DIR)
    metadata = {
        "provider": config.provider,
        "embedding_model": config.embedding_model,
        "sources": _source_fingerprint([str(path) for path in data_files]),
    }
    cached = store.load_metadata()
    can_reuse = (
        INDEX_DIR.exists()
        and cached.get("provider") == metadata["provider"]
        and cached.get("embedding_model") == metadata["embedding_model"]
        and cached.get("sources") == metadata["sources"]
    )

    if can_reuse:
        retriever = store.load(k=k)
        chunk_count = cached.get("chunk_count", 0)
        source_names = cached.get("source_names", [])
        warnings = cached.get("warnings", [])
    else:
        with st.status("Indexing the data folder…", expanded=True) as status:
            status.write("Loading .pdf/.md/.txt, then URLs from url.txt…")
            chunks = processor.load_data_directory(DATA_DIR)
            status.write(f"Embedding {len(chunks)} chunks with {config.embedding_model}…")
            retriever = store.create_retriever(chunks, k=k)
            chunk_count = len(chunks)
            source_names = sorted({source_label(doc) for doc in chunks})
            metadata.update(
                {
                    "chunk_count": chunk_count,
                    "source_names": source_names,
                }
            )
            store.save_metadata(metadata)
            status.update(label=f"Indexed {chunk_count} chunks", state="complete")
            warnings = []

    if st.session_state.llm is None:
        st.session_state.llm = config.get_llm()
    pipeline = GraphBuilder(retriever, st.session_state.llm, mode=mode)
    pipeline.build_graph()
    st.session_state.pipeline = pipeline
    st.session_state.chunk_count = chunk_count
    st.session_state.source_names = source_names
    st.session_state.ingest_warnings = warnings


def bootstrap_knowledge_base() -> None:
    if st.session_state.pipeline:
        return
    config = st.session_state.config or Config(provider="ollama")
    apply_settings(config)


def render_sidebar() -> None:
    with st.sidebar:
        st.markdown("### ◎ Atelier")
        st.caption("Configure the model that will read your corpus.")

        provider = st.selectbox("Provider", list(MODELS.keys()))
        llm_model = st.selectbox("LLM model", MODELS[provider]["llm"], key=f"llm_{provider}")
        embedding_model = st.selectbox(
            "Embedding model",
            MODELS[provider]["embedding"],
            key=f"embed_{provider}",
        )
        api_key = ""
        base_url = MODELS[provider].get("base_url", "")
        if provider == "openai":
            api_key = st.text_input("API key", type="password")
        else:
            base_url = st.text_input("Ollama base URL", value=base_url or "http://localhost:11434")

        st.session_state.top_k = st.slider("Documents to retrieve", 2, 10, 4)
        st.session_state.agent_mode = st.selectbox(
            "Answering mode",
            options=["rag", "react"],
            format_func=lambda value: "Classic RAG" if value == "rag" else "ReAct + Wikipedia",
        )

        if st.button("Apply model settings", type="primary", use_container_width=True):
            try:
                config = Config(
                    provider=provider,
                    llm_model=llm_model,
                    embedding_model=embedding_model,
                    api_key=api_key,
                    base_url=base_url,
                )
                apply_settings(config)
                st.success(
                    f"Ready · {config.provider} · {config.llm_model} · "
                    f"{st.session_state.chunk_count} chunks from data/"
                )
            except Exception as error:
                st.error(str(error))

        st.divider()
        if st.session_state.settings_ready and st.session_state.config:
            config = st.session_state.config
            st.markdown(
                f"**Active:** `{config.provider}`  \n"
                f"**LLM:** `{config.llm_model}`  \n"
                f"**Embed:** `{config.embedding_model}`  \n"
                f"**Key:** {'provided' if config.api_key else 'missing'}"
            )
        else:
            st.info("Drop .pdf, .md, .txt, or a URL list file into `data/`. No code change needed.")


def render_hero() -> None:
    st.markdown(
        """
        <div class="hero">
            <div class="hero-kicker">Document intelligence</div>
            <h1>Ask a private library, not the whole internet.</h1>
            <p>Drop PDFs, markdown, text, or a url.txt list into data/. The library updates itself.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_corpus_panel() -> None:
    st.markdown("#### Knowledge base")
    st.caption("Auto-loads `.pdf`, `.md`, `.txt`. If the name starts with `url.txt`, those lines are loaded as URLs.")

    metrics = st.columns(3)
    with metrics[0]:
        st.markdown(
            f'<div class="stat-card"><div class="label">Chunks</div><div class="value">{st.session_state.chunk_count}</div></div>',
            unsafe_allow_html=True,
        )
    with metrics[1]:
        st.markdown(
            f'<div class="stat-card"><div class="label">Sources</div><div class="value">{len(st.session_state.source_names)}</div></div>',
            unsafe_allow_html=True,
        )
    with metrics[2]:
        mode_label = "ReAct" if st.session_state.get("agent_mode") == "react" else "RAG"
        st.markdown(
            f'<div class="stat-card"><div class="label">Mode</div><div class="value">{mode_label}</div></div>',
            unsafe_allow_html=True,
        )
    if st.session_state.source_names:
        chips = " ".join(
            f'<span class="source-chip">{name}</span>' for name in st.session_state.source_names[:12]
        )
        st.markdown(chips, unsafe_allow_html=True)
    for warning in st.session_state.get("ingest_warnings") or []:
        st.warning(warning)


def render_chat() -> None:
    st.markdown("#### Conversation")
    if not st.session_state.pipeline:
        st.markdown(
            """
            <div class="panel empty-state">
                <h3>The desk is empty</h3>
                <p>Waiting for the data folder to load into the vector store.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message.get("sources"):
                with st.expander("Sources"):
                    for index, doc in enumerate(message["sources"], start=1):
                        st.markdown(f"**{index}. {source_label(doc)}**")
                        st.caption(doc.page_content[:500] + ("…" if len(doc.page_content) > 500 else ""))

    question = st.chat_input("Ask the library a question")
    if not question:
        return
    st.session_state.messages.append({"role": "user", "content": question, "sources": []})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Reading the stacks…"):
            try:
                result = st.session_state.pipeline.invoke(question)
                answer = result.get("answer") or "No answer produced."
                sources = result.get("retrieved_documents") or []
            except Exception as error:
                answer = f"The pipeline failed: {error}"
                sources = []
        st.markdown(answer)
        if sources:
            with st.expander("Sources"):
                for index, doc in enumerate(sources, start=1):
                    st.markdown(f"**{index}. {source_label(doc)}**")
                    st.caption(doc.page_content[:500] + ("…" if len(doc.page_content) > 500 else ""))
    st.session_state.messages.append(
        {"role": "assistant", "content": answer, "sources": sources}
    )


def main() -> None:
    init_state()
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    render_sidebar()
    try:
        bootstrap_knowledge_base()
    except Exception as error:
        st.error(str(error))
    render_hero()
    left, right = st.columns((1.05, 1.2), gap="large")
    with left:
        st.markdown('<div class="panel">', unsafe_allow_html=True)
        render_corpus_panel()
        st.markdown("</div>", unsafe_allow_html=True)
    with right:
        render_chat()


if __name__ == "__main__":
    main()
