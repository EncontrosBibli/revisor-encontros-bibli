import re
from io import BytesIO

import google.generativeai as genai
import streamlit as st
from docx import Document

# --- 1. CONFIGURAÇÃO DA PÁGINA ---
st.set_page_config(
    page_title="Editoria Encontros Bibli",
    layout="wide",
    page_icon="logo_revista.png",
)

# --- 2. ESTILIZAÇÃO CSS (Roxo, Laranja e Branco - Padrão Encontros Bibli) ---
st.markdown(
    """
    <style>
    .stApp { background-color: #f0f2f5; }
    [data-testid="stSidebar"] { background-color: #70298d; }
    [data-testid="stSidebar"] * { color: white !important; }

    .main-header {
        background-color: #70298d;
        padding: 25px;
        border-radius: 0px 0px 10px 10px;
        color: white !important;
        margin-bottom: 25px;
        box-shadow: 0 4px 6px rgba(0,0,0,0.1);
    }

    .main-header h1, .main-header p { color: white !important; margin: 0; }

    .logo-eb {
        background-color: white; color: #70298d; padding: 5px 12px;
        border-radius: 6px; margin-right: 15px;
        border-left: 6px solid #ff8c00; box-shadow: 3px 3px 0px #ff8c00;
        font-family: 'Arial Black', sans-serif;
    }

    h1, h2, h3 { color: #31333f !important; font-family: 'Segoe UI', sans-serif; }

    .stButton>button {
        width: 100%; border-radius: 8px;
        background-color: #70298d; color: white !important;
        font-weight: bold; border: none; padding: 0.6rem;
    }

    .stButton>button:hover {
        background-color: #5a2172; border: 1px solid #ff8c00; color: #ff8c00 !important;
    }

    .stTabs { background-color: #ffffff; padding: 20px; border-radius: 12px; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
    </style>
    """,
    unsafe_allow_html=True,
)

# Cabeçalho Estilizado
st.markdown(
    """
    <div class="main-header">
        <h1><span class="logo-eb">EB</span> Editor de Encontros Bibli</h1>
        <p>Sistema de Revisão Técnica - Sincronizado com Tutorial 10/04/2025</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# --- 3. LOGO SIDEBAR ---
try:
    st.sidebar.image("logo_revista.png", use_container_width=True)
except Exception:
    st.sidebar.write("## Encontros Bibli")

st.sidebar.markdown("---")


# --- 4. FUNÇÕES DE APOIO ---
def extrair_texto_docx(arquivo_docx) -> str:
    """Extrai cabeçalhos, parágrafos e tabelas do DOCX preservando a ordem geral."""
    doc = Document(arquivo_docx)
    partes = []

    # Cabeçalhos das seções (sem duplicar textos iguais em sequência)
    cabecalhos_vistos = set()
    for section in doc.sections:
        texto_hdr = "\n".join(
            p.text.strip() for p in section.header.paragraphs if p.text.strip()
        )
        if texto_hdr and texto_hdr not in cabecalhos_vistos:
            cabecalhos_vistos.add(texto_hdr)
            partes.append(f"[CABEÇALHO]\n{texto_hdr}")

    # Parágrafos do corpo
    for p in doc.paragraphs:
        texto = p.text.strip()
        if texto:
            partes.append(texto)

    # Tabelas (útil para quadros, metadados tabulados ou ilustrações em tabela)
    for idx_tab, tabela in enumerate(doc.tables, start=1):
        linhas_tab = []
        for row in tabela.rows:
            celulas = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(celulas):
                linhas_tab.append(" | ".join(celulas))
        if linhas_tab:
            partes.append(f"[TABELA/QUADRO {idx_tab}]\n" + "\n".join(linhas_tab))

    return "\n\n".join(partes)


def localizar_indice_referencias(texto: str) -> int:
    """Tenta localizar o início da seção de referências no texto."""
    padrao = re.compile(
        r"^\s*(?:#+\s*)?(?:\d+[\.\s]+)?refer[êe]ncias(?:\s+bibliogr[áa]ficas)?\s*$",
        re.IGNORECASE | re.MULTILINE,
    )
    matches = list(padrao.finditer(texto))
    if matches:
        # Prioriza ocorrência na segunda metade do documento para evitar sumários/introduções
        metade = len(texto) // 2
        posteriores = [m.start() for m in matches if m.start() >= metade]
        if posteriores:
            return posteriores[-1]
        return matches[-1].start()
    return -1


def preparar_blocos_texto(texto: str) -> dict:
    """Monta trechos direcionados para cada aba sem cortes cegos em artigos longos."""
    idx_ref = localizar_indice_referencias(texto)

    bloco_maquetacao = texto[:16000]

    if idx_ref != -1:
        bloco_referencias = texto[idx_ref : idx_ref + 14000]
        corpo_ate_ref = texto[:idx_ref]
        # Pega o corpo principal (após abertura inicial) + o trecho de referências para cruzamento
        corpo_meio = corpo_ate_ref[800:16000] if len(corpo_ate_ref) > 800 else corpo_ate_ref
        bloco_gramatica_cruzamento = (
            f"{corpo_meio}\n\n--- SEÇÃO DE REFERÊNCIAS ---\n{texto[idx_ref : idx_ref + 10000]}"
        )
    else:
        bloco_referencias = texto[-12000:] if len(texto) > 12000 else texto
        corpo_meio = texto[800:16000] if len(texto) > 800 else texto
        fim_fallback = texto[-9000:] if len(texto) > 9000 else ""
        bloco_gramatica_cruzamento = (
            f"{corpo_meio}\n\n--- TRECHO FINAL (REFERÊNCIAS) ---\n{fim_fallback}"
        )

    return {
        "maquetacao": bloco_maquetacao,
        "gramatica": bloco_gramatica_cruzamento,
        "referencias": bloco_referencias,
        "referencias_encontradas": idx_ref != -1,
    }


def _adicionar_texto_com_negrito(paragrafo, texto_linha: str):
    """Converte trechos **negrito** em runs formatados no python-docx."""
    partes = re.split(r"(\*\*.*?\*\*)", texto_linha)
    for parte in partes:
        if not parte:
            continue
        if parte.startswith("**") and parte.endswith("**") and len(parte) > 4:
            run = paragrafo.add_run(parte[2:-2])
            run.bold = True
        else:
            paragrafo.add_run(parte)


def gerar_docx(conteudo: str, titulo: str) -> BytesIO:
    """Gera relatório DOCX com hierarquia básica de títulos, listas e negrito."""
    doc = Document()
    doc.add_heading(titulo, level=0)

    for linha_bruta in conteudo.split("\n"):
        linha = linha_bruta.strip()
        if not linha:
            continue

        if linha.startswith("### "):
            doc.add_heading(linha[4:].replace("**", ""), level=3)
        elif linha.startswith("## "):
            doc.add_heading(linha[3:].replace("**", ""), level=2)
        elif linha.startswith("# "):
            doc.add_heading(linha[2:].replace("**", ""), level=1)
        elif re.match(r"^[-*•]\s+", linha):
            texto_item = re.sub(r"^[-*•]\s+", "", linha)
            p = doc.add_paragraph(style="List Bullet")
            _adicionar_texto_com_negrito(p, texto_item)
        else:
            p = doc.add_paragraph()
            _adicionar_texto_com_negrito(p, linha)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def realizar_analise(prompt: str, api_key: str) -> str:
    try:
        genai.configure(api_key=api_key)
        modelos_validos = [
            m.name
            for m in genai.list_models()
            if "generateContent" in m.supported_generation_methods
        ]
        if not modelos_validos:
            return "❌ Erro: Nenhum modelo compatível com generateContent encontrado para esta chave."

        nome_modelo = next(
            (m for m in modelos_validos if "gemini-1.5-flash" in m), modelos_validos[0]
        )
        model = genai.GenerativeModel(nome_modelo)
        response = model.generate_content(prompt)
        return response.text or "⚠️ O modelo retornou uma resposta vazia."
    except Exception as e:
        if "429" in str(e):
            return "⚠️ ERRO_COTA: Limite de requisições atingido. Aguarde 60s."
        return f"❌ Erro na API: {str(e)}"


# --- 5. INTERFACE ---
with st.sidebar:
    st.header("Configuração")
    api_key_input = st.text_input("🔑 API Key:", type="password")
    api_key = api_key_input if api_key_input else st.secrets.get("GEMINI_API_KEY", "")
    if st.button("🧹 Limpar Sessão"):
        st.session_state.clear()
        st.rerun()

if not api_key:
    st.info("👈 Por favor, insira sua API Key na lateral para ativar o sistema.")
    st.stop()

artigo_file = st.file_uploader("📂 Subir Artigo para Revisão (DOCX)", type="docx")

if artigo_file:
    with st.spinner("⏳ Processando documento (parágrafos, tabelas e cabeçalhos)..."):
        try:
            texto_artigo = extrair_texto_docx(artigo_file)
            if not texto_artigo.strip():
                st.warning("⚠️ Nenhum texto foi extraído do arquivo DOCX.")
                st.stop()

            blocos = preparar_blocos_texto(texto_artigo)
            st.success(
                f"✅ Artigo '{artigo_file.name}' carregado! "
                f"({len(texto_artigo):,} caracteres extraídos)"
            )
            if not blocos["referencias_encontradas"]:
                st.caption(
                    "ℹ️ Cabeçalho 'Referências' não identificado explicitamente; "
                    "usando o trecho final do documento para referências/cruzamento."
                )
        except Exception as e:
            st.error(f"Erro ao processar DOCX: {e}")
            st.stop()

    tab1, tab2, tab3 = st.tabs(
        ["📐 Maquetação & Forma", "✍️ Gramática & Citações", "📚 Referências (ABNT)"]
    )

    with tab1:
        st.subheader("Análise de Maquetação e Identidade Visual")
        if st.button("Executar Análise de Forma"):
            with st.spinner("Conferindo normas e tipologia..."):
                prompt = (
                    "Aja como Editor de Layout da Revista Encontros Bibli. Analise conforme o Tutorial 10/04/2025:\n\n"
                    "1. TIPOLOGIA (Cabeçalho 1ª pág / início): Verificar se é Artigo original, de dados, Ensaio ou Estudo de casos. Traduzir se EN/ES.\n"
                    "2. FORMATO CORPO: Justificado, recuo 1,25cm, espaçamento 1,5.\n"
                    "3. ILUSTRAÇÕES: Tabelas/Quadros/Figuras devem ter Título ACIMA e Fonte ABAIXO. Verificar se são citadas no texto antes de aparecerem.\n"
                    "4. TÍTULOS: PT (Arial Black 16, MAIÚSCULO), EN (Arial 10, minúsculo, Negrito).\n"
                    "5. METADADOS: Remover 'uso exclusivo'. Palavras-chave separadas por PONTO (.).\n"
                    f"\nTexto:\n{blocos['maquetacao']}"
                )
                res = realizar_analise(prompt, api_key)
                st.markdown(res)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Revisao_Maquetacao"),
                    "maquetacao.docx",
                )

    with tab2:
        st.subheader("Revisão Linguística e Cruzamento de Citações")
        if st.button("Executar Revisão e Cruzamento"):
            with st.spinner("Analisando gramática e cruzando referências..."):
                prompt = (
                    "Aja como revisor da Encontros Bibli. Analise NBR 10520 e Gramática:\n"
                    "1. CITAÇÕES LONGAS: Recuo 4cm, Arial 10, sem aspas. 'et al.' em itálico.\n"
                    "2. CRUZAMENTO CRÍTICO: Verifique se CADA autor citado no texto aparece na lista de referências ao final. Liste quem falta.\n"
                    f"\n{blocos['gramatica']}"
                )
                res = realizar_analise(prompt, api_key)
                st.markdown(res)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Revisao_Citacoes"),
                    "gramatica_e_citacoes.docx",
                )

    with tab3:
        st.subheader("Validação de Referências (NBR 6023)")
        if st.button("Validar Referências"):
            with st.spinner("Conferindo ABNT..."):
                prompt = (
                    "Aja como Bibliotecário da UFSC. Valide conforme NBR 6023:\n"
                    "1. TÍTULO DA OBRA: Em NEGRITO.\n"
                    "2. DOI: Obrigatório em formato URL (https://doi.org/...).\n"
                    "3. NOMES: Sobrenome, Nome. Verifique ordem alfabética.\n"
                    f"\nReferências:\n{blocos['referencias']}"
                )
                res = realizar_analise(prompt, api_key)
                st.markdown(res)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Referencias"),
                    "referencias.docx",
                )
