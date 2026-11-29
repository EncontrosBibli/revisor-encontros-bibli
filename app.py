import re
import time
from datetime import datetime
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

    cabecalhos_vistos = set()
    for section in doc.sections:
        texto_hdr = "\n".join(
            p.text.strip() for p in section.header.paragraphs if p.text.strip()
        )
        if texto_hdr and texto_hdr not in cabecalhos_vistos:
            cabecalhos_vistos.add(texto_hdr)
            partes.append(f"[CABEÇALHO]\n{texto_hdr}")

    for p in doc.paragraphs:
        texto = p.text.strip()
        if texto:
            partes.append(texto)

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
        r"^\s*(?:#+\s*)?(?:\d+[\.\s]+)?(?:refer[êe]ncias(?:\s+bibliogr[áa]ficas)?|references)\s*$",
        re.IGNORECASE | re.MULTILINE,
    )
    matches = list(padrao.finditer(texto))
    if matches:
        metade = len(texto) // 2
        posteriores = [m.start() for m in matches if m.start() >= metade]
        if posteriores:
            return posteriores[-1]
        return matches[-1].start()
    return -1


def extrair_contexto_ilustracoes(texto: str) -> str:
    """Coleta menções, legendas e fontes de Figuras, Tabelas e Quadros ao longo de todo o texto."""
    paragrafos = [p.strip() for p in texto.split("\n\n") if p.strip()]
    padrao_ilust = re.compile(
        r"\b(figura|figure|tabela|table|quadro|cuadro|gr[áa]fico|fonte|fuente|source)\s*\d*\b",
        re.IGNORECASE,
    )
    selecionados = []
    for idx, p in enumerate(paragrafos):
        if padrao_ilust.search(p):
            inicio = max(0, idx - 2)
            fim = min(len(paragrafos), idx + 5)
            bloco = "\n".join(paragrafos[inicio:fim])
            if bloco not in selecionados:
                selecionados.append(bloco)

    resumo_ilust = "\n\n---\n".join(selecionados)
    return resumo_ilust[:45000]


def preparar_blocos_texto(texto: str) -> dict:
    """Monta trechos completos e direcionados para cada aba."""
    idx_ref = localizar_indice_referencias(texto)

    abertura = texto[:12000]
    ilustracoes = extrair_contexto_ilustracoes(texto)
    bloco_maquetacao = (
        f"--- ABERTURA E METADADOS DO ARTIGO ---\n{abertura}\n\n"
        f"--- OCORRÊNCIAS DE FIGURAS, TABELAS, QUADROS E FONTES NO ARTIGO INTEIRO ---\n"
        f"{ilustracoes if ilustracoes else 'Nenhuma legenda/menção explícita detectada automaticamente.'}"
    )

    if idx_ref != -1:
        bloco_referencias = texto[idx_ref : idx_ref + 25000]
        corpo_completo = texto[:idx_ref][:65000]
        bloco_gramatica_cruzamento = (
            f"--- CORPO COMPLETO DO ARTIGO (ATÉ AS REFERÊNCIAS) ---\n{corpo_completo}\n\n"
            f"--- LISTA COMPLETA DE REFERÊNCIAS ---\n{bloco_referencias}"
        )
    else:
        bloco_referencias = texto[-22000:] if len(texto) > 22000 else texto
        corpo_completo = texto[:65000]
        bloco_gramatica_cruzamento = (
            f"--- TEXTO DO ARTIGO ---\n{corpo_completo}\n\n"
            f"--- TRECHO FINAL (REFERÊNCIAS) ---\n{bloco_referencias}"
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


def realizar_analise(prompt: str, api_key: str, tentativas: int = 3) -> str:
    """Executa a análise com retentativa automática em caso de erro 429 (cota por minuto)."""
    genai.configure(api_key=api_key)
    try:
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
    except Exception as e:
        return f"❌ Erro ao inicializar modelo Gemini: {str(e)}"

    for tentativa in range(1, tentativas + 1):
        try:
            response = model.generate_content(prompt)
            return response.text or "⚠️ O modelo retornou uma resposta vazia."
        except Exception as e:
            erro_str = str(e)
            if "429" in erro_str or "ResourceExhausted" in erro_str:
                if tentativa < tentativas:
                    time.sleep(20 * tentativa)
                    continue
                return (
                    "⚠️ **ERRO_COTA (429):** Limite de requisições ou tokens por minuto da API gratuita "
                    "atingido. Aguarde cerca de 60 segundos antes de clicar novamente."
                )
            return f"❌ Erro na API: {erro_str}"

    return "⚠️ Não foi possível concluir a análise após novas tentativas."


# --- 5. INTERFACE ---
with st.sidebar:
    st.header("Configuração")
    api_key_input = st.text_input("🔑 API Key:", type="password")
    api_key = api_key_input if api_key_input else st.secrets.get("GEMINI_API_KEY", "")
    st.caption("💡 Dica: no plano gratuito, aguarde ~15–30s entre uma aba e outra para evitar erro 429.")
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
            with st.spinner("Conferindo normas, tipologia e ilustrações..."):
                prompt = (
                    "Aja como Editor de Layout da Revista Encontros Bibli. Dirija-se à equipe editorial de forma objetiva e direta, "
                    "sem usar nomes pessoais fictícios ou inventados. Analise conforme o Tutorial 10/04/2025:\n\n"
                    "1. TIPOLOGIA (Cabeçalho 1ª pág / início): Verificar se consta explicitamente Artigo original, Artigo de dados, Ensaio ou Estudo de casos (traduzido se EN/ES).\n"
                    "2. FORMATO CORPO: Lembrar requisitos de texto justificado, recuo 1,25cm e espaçamento 1,5 (informando o que não é visível em texto puro).\n"
                    "3. ILUSTRAÇÕES (Tabelas, Quadros e Figuras): Analise o bloco de ocorrências extraídas do artigo inteiro. Verifique cada Figura, Tabela ou Quadro encontrado: se foi chamado no texto antes de aparecer, se tem Título ACIMA e Fonte ABAIXO.\n"
                    "4. TÍTULOS: PT/idioma principal (Arial Black 16, MAIÚSCULO), EN (Arial 10, minúsculo, Negrito).\n"
                    "5. METADADOS: Remover 'uso exclusivo'. Palavras-chave separadas por PONTO (.).\n\n"
                    "REGRA DE RIGOR: Não invente ausência de elementos se eles estiverem presentes no bloco abaixo.\n"
                    f"\n{blocos['maquetacao']}"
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
                    "Aja como revisor acadêmico da Encontros Bibli. Dirija-se à equipe editorial e aos autores de forma objetiva, "
                    "sem usar nomes pessoais fictícios ou inventados. Analise NBR 10520 e Gramática no idioma do manuscrito:\n"
                    "1. CITAÇÕES LONGAS E CURTAS: Citações com mais de 3 linhas exigem recuo 4cm, Arial 10, sem aspas; 'et al.' em itálico. Se não houver citações longas no texto fornecido, declare isso explicitamente sem inventar problemas.\n"
                    "2. CRUZAMENTO CRÍTICO (TEXTO x REFERÊNCIAS): Leia TODO o corpo do texto enviado (incluindo citações narrativas como 'Autor y Autor (Ano)' e entre parênteses '(Autor, Ano)') e compare com a lista completa de referências:\n"
                    "   - Liste autores citados no corpo do texto que estão AUSENTES nas referências.\n"
                    "   - Liste referências que realmente NÃO aparecem em nenhum ponto do corpo do texto enviado (releia o texto inteiro antes de afirmar que uma obra não foi citada).\n"
                    "3. GRAMÁTICA E ESTILO: Aponte eventuais desvios gramaticais ou de clareza no idioma do artigo.\n"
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
        st.subheader("Auditoria de Referências (NBR 6023 e Credibilidade)")
        if st.button("Auditar Referências"):
            data_hoje = datetime.now().strftime("%d/%m/%Y")
            with st.spinner("Auditando referências item a item..."):
                prompt = (
                    "Aja como Bibliotecário da UFSC em atuação na Encontros Bibli, sem usar nomes pessoais fictícios ou inventados. "
                    f"DATA DE REFERÊNCIA ATUAL: {data_hoje}. Qualquer data de publicação ou acesso igual ou anterior a {data_hoje} NÃO é data futura.\n\n"
                    "PROIBIÇÃO ABSOLUTA DE MODIFICAÇÃO: NÃO reescreva, NÃO corrija, NÃO numere, NÃO reordene e NÃO altere o texto original das referências. "
                    "Sua função é APENAS auditar e apontar conformidades, inconformidades normativas (NBR 6023 e regras da revista) e indícios de inconsistência ou possível invenção/alucinação.\n\n"
                    "REGRA DE DATAS E CRONOLOGIA: Uma obra só pode ser acessada após ou no momento de sua publicação (ou publicação antecipada/ahead of print/online first). "
                    "Apenas sinalize inconsistência cronológica se houver data posterior a " + data_hoje + " ou se a data de acesso for anterior à data de publicação sem explicação plausível.\n\n"
                    "Para CADA referência da lista, avalie de forma objetiva:\n"
                    "1. Título da obra / periódico: se a estrutura e o título fazem sentido e indicam publicação em veículo real.\n"
                    "2. DOI: se o formato de DOI/URL é válido e coerente com os dados da referência (lembrando que a verificação de link ativo/HTTP ao vivo exige consulta externa e não é feita diretamente pelo modelo).\n"
                    "3. URL: se o endereço/domínio informado é coerente com o veículo ou repositório declarado (sem afirmar que está online/ativo sem teste externo).\n"
                    "4. Local / veículo de publicação: se revista, editora, cidade ou base informada condiz com a obra.\n"
                    "5. Livro / capítulo de livro: se houver livro ou capítulo, verifique coerência da obra maior, autoria/organização, paginação e publicação.\n"
                    "6. Legislação / leis: se houver lei, decreto ou norma jurídica, avalie a consistência da identificação e se há indício de inconsistência ou possível invenção.\n"
                    "7. Status de credibilidade: classifique como [Consistência aparente], [Inconsistência / indício suspeito] ou [Não confirmável sem consulta externa], sem afirmar categoricamente que é invenção de IA apenas por não reconhecer a obra ou por datas válidas até " + data_hoje + ".\n\n"
                    "Ao final, apresente um RESUMO GERAL com a contagem de itens por status e os principais alertas encontrados.\n"
                    f"\nReferências:\n{blocos['referencias']}"
                )
                res = realizar_analise(prompt, api_key)
                st.markdown(res)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Auditoria_Referencias"),
                    "referencias.docx",
                )
