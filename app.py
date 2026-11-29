import re
import time
from datetime import datetime
from io import BytesIO
from urllib.parse import quote

import google.generativeai as genai
import requests
import streamlit as st
from docx import Document
from docx.shared import RGBColor

# --- CONSTANTES ---
COR_VERMELHA_HEX = "#c62828"
COR_VERMELHA_RGB = RGBColor.from_string("C62828")
TEMPO_ESPERA_API = 60
LIMITE_REF = 30000
MODELO_AUTO = "Automático (após contagem de caracteres)"
MODELOS_FALLBACK = [
    "models/gemini-2.5-flash-lite",
    "models/gemini-2.5-flash",
    "models/gemini-2.0-flash-lite",
    "models/gemini-2.0-flash",
]
HEADERS_HTTP = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}


def _rx(padrao: str) -> re.Pattern:
    return re.compile(padrao, re.IGNORECASE | re.MULTILINE)


_TITULO_REF = _rx(
    r"^\s*(?:#+\s*)?(?:\d+[\.\s]+)?(?:refer[êe]ncias(?:\s+bibliogr[áa]ficas)?|references)\s*$"
)
_PROXIMA_SECAO = _rx(
    r"^\s*(?:#+\s*)?(?:\d+[\.\s]+)?(?:notas(?:\s+de\s+fim)?|ap[êe]ndice|anexo|gloss[áa]rio|agradecimentos)\s*$"
)
_ILUSTRACAO = _rx(
    r"\b(figura|figure|tabela|table|quadro|cuadro|gr[áa]fico|fonte|fuente|source)\s*\d*\b"
)
_DOI = _rx(r"(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/[^\s<>\"']+")
_URL = _rx(r"https?://[^\s<>\"']+")
_URL_DOI = _rx(r"^https?://(?:dx\.)?doi\.org/10\.")
_PREFIXO_DOI = _rx(r"^https?://(?:dx\.)?doi\.org/")
_FORMATO_DOI = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
_TEM_LINK = re.compile(r"https?://|10\.\d{4,9}/")
# Um único grupo de captura: re.split devolve trechos normais (índices pares) e alertas (ímpares)
_MARCADORES_VERMELHOS = _rx(
    r"(\[Inconsistência / indício suspeito\]|"
    r"\[Não confirmável sem consulta externa\]|"
    r"\[Problema / alerta\]|"
    r"NÃO encontrado no Crossref \(HTTP 404\)|"
    r"formato inválido|"
    r"falha de conexão \([^)]+\)[^.\n]*|"
    r"falha temporária/rede[^.\n]*|"
    r"erro SSL/rede[^.\n]*|"
    r"HTTP (?:4\d\d|5\d\d)[^.\n]*)"
)

# --- 1. PÁGINA E ESTILO (Roxo, Laranja e Branco - Padrão Encontros Bibli) ---
st.set_page_config(page_title="Editoria Encontros Bibli", layout="wide", page_icon="logo_revista.png")

st.markdown(
    """
    <style>
    .stApp { background-color: #f0f2f5; }
    [data-testid="stSidebar"] { background-color: #70298d; }
    [data-testid="stSidebar"] label, [data-testid="stSidebar"] p, [data-testid="stSidebar"] span,
    [data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3,
    [data-testid="stSidebar"] .stMarkdown { color: white !important; }
    [data-testid="stSidebar"] input, [data-testid="stSidebar"] textarea,
    [data-testid="stSidebar"] [data-baseweb="select"] > div,
    [data-testid="stSidebar"] [data-baseweb="input"] > div {
        background-color: #ffffff !important; color: #222222 !important;
    }
    [data-testid="stSidebar"] [data-baseweb="select"] span,
    [data-testid="stSidebar"] [data-baseweb="select"] input,
    [data-testid="stSidebar"] [data-baseweb="select"] svg { color: #222222 !important; fill: #222222 !important; }
    [data-baseweb="popover"] li, [role="option"] { background-color: #ffffff !important; color: #222222 !important; }
    .main-header {
        background-color: #70298d; padding: 25px; border-radius: 0 0 10px 10px;
        color: white !important; margin-bottom: 25px; box-shadow: 0 4px 6px rgba(0,0,0,0.1);
    }
    .main-header h1, .main-header p { color: white !important; margin: 0; }
    .logo-eb {
        background-color: white; color: #70298d; padding: 5px 12px; border-radius: 6px; margin-right: 15px;
        border-left: 6px solid #ff8c00; box-shadow: 3px 3px 0 #ff8c00; font-family: 'Arial Black', sans-serif;
    }
    h1, h2, h3 { color: #31333f !important; font-family: 'Segoe UI', sans-serif; }
    .stButton>button {
        width: 100%; border-radius: 8px; background-color: #70298d; color: white !important;
        font-weight: bold; border: none; padding: 0.6rem;
    }
    .stButton>button:hover { background-color: #5a2172; border: 1px solid #ff8c00; color: #ff8c00 !important; }
    .stTabs { background-color: #ffffff; padding: 20px; border-radius: 12px; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
    </style>
    <div class="main-header">
        <h1><span class="logo-eb">EB</span> Editor de Encontros Bibli</h1>
        <p>Sistema de Revisão Técnica - Sincronizado com Tutorial 10/04/2025</p>
    </div>
    """,
    unsafe_allow_html=True,
)

try:
    st.sidebar.image("logo_revista.png", use_container_width=True)
except Exception:
    st.sidebar.write("## Encontros Bibli")
st.sidebar.markdown("---")


# --- 2. EXTRAÇÃO E PREPARO DO TEXTO ---
def extrair_texto_docx(arquivo_docx) -> str:
    """Extrai cabeçalhos, parágrafos e tabelas do DOCX preservando a ordem geral."""
    doc = Document(arquivo_docx)
    partes, vistos = [], set()

    for section in doc.sections:
        hdr = "\n".join(p.text.strip() for p in section.header.paragraphs if p.text.strip())
        if hdr and hdr not in vistos:
            vistos.add(hdr)
            partes.append(f"[CABEÇALHO]\n{hdr}")

    partes += [p.text.strip() for p in doc.paragraphs if p.text.strip()]

    for idx, tabela in enumerate(doc.tables, start=1):
        linhas = []
        for row in tabela.rows:
            celulas = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(celulas):
                linhas.append(" | ".join(celulas))
        if linhas:
            partes.append(f"[TABELA/QUADRO {idx}]\n" + "\n".join(linhas))

    return "\n\n".join(partes)


def localizar_indice_referencias(texto: str) -> int:
    """Início da seção de Referências (título isolado); prefere ocorrências na segunda metade."""
    posicoes = [m.start() for m in _TITULO_REF.finditer(texto)]
    if not posicoes:
        return -1
    posteriores = [p for p in posicoes if p >= len(texto) // 2]
    return (posteriores or posicoes)[-1]


def localizar_fim_referencias(trecho: str) -> int:
    """Delimita o fim das Referências se houver outra seção isolada (Notas, Apêndice, Anexo...)."""
    match = _PROXIMA_SECAO.search(trecho, pos=trecho.find("\n") + 1)
    return match.start() if match else len(trecho)


def extrair_contexto_ilustracoes(texto: str) -> str:
    """Coleta menções, legendas e fontes de Figuras, Tabelas e Quadros no texto todo."""
    paragrafos = [p.strip() for p in texto.split("\n\n") if p.strip()]
    selecionados = []
    for idx, p in enumerate(paragrafos):
        if _ILUSTRACAO.search(p):
            bloco = "\n".join(paragrafos[max(0, idx - 2): idx + 5])
            if bloco not in selecionados:
                selecionados.append(bloco)
    return "\n\n---\n".join(selecionados)[:45000]


def preparar_blocos_texto(texto: str) -> dict:
    """Monta os trechos direcionados a cada aba, preservando o lote integral de Referências."""
    idx_ref = localizar_indice_referencias(texto)
    ilustracoes = extrair_contexto_ilustracoes(texto)
    maquetacao = (
        f"--- ABERTURA E METADADOS DO ARTIGO ---\n{texto[:12000]}\n\n"
        f"--- OCORRÊNCIAS DE FIGURAS, TABELAS, QUADROS E FONTES NO ARTIGO INTEIRO ---\n"
        f"{ilustracoes or 'Nenhuma legenda/menção explícita detectada automaticamente.'}"
    )

    if idx_ref != -1:
        bruto = texto[idx_ref:]
        refs = bruto[: localizar_fim_referencias(bruto)].strip()
        corpo = texto[:idx_ref][:65000]
        rotulos = ("CORPO COMPLETO DO ARTIGO (ATÉ AS REFERÊNCIAS)", "LISTA COMPLETA DE REFERÊNCIAS")
    else:
        refs = texto[-15000:].strip()
        corpo = texto[:65000]
        rotulos = ("TEXTO DO ARTIGO", "TRECHO FINAL (REFERÊNCIAS)")

    gramatica = f"--- {rotulos[0]} ---\n{corpo}\n\n--- {rotulos[1]} ---\n{refs[:25000]}"
    return {
        "maquetacao": maquetacao,
        "gramatica": gramatica,
        "referencias": refs[:LIMITE_REF],
        "caracteres_maquetacao": len(maquetacao),
        "caracteres_gramatica": len(gramatica),
        "caracteres_ref_exatos": len(refs),
        "referencias_encontradas": idx_ref != -1,
        "referencias_truncadas": len(refs) > LIMITE_REF,
    }


@st.cache_data(show_spinner="⏳ Processando documento (parágrafos, tabelas e cabeçalhos)...")
def processar_artigo(conteudo: bytes):
    """Evita reprocessar o DOCX a cada interação da interface."""
    texto = extrair_texto_docx(BytesIO(conteudo))
    return len(texto), (preparar_blocos_texto(texto) if texto.strip() else None)


# --- 3. VERIFICAÇÃO DE DOIs E URLs ---
def _limpar_pontuacao_final(texto_url: str) -> str:
    return texto_url.rstrip(".,;)]\"'")


def _requisitar_com_retry(chamada):
    """Executa a chamada até 2 vezes; erros SSL sobem direto para tratamento próprio."""
    for tentativa in range(2):
        try:
            return chamada()
        except requests.exceptions.SSLError:
            raise
        except requests.RequestException:
            if tentativa == 1:
                raise
            time.sleep(1.5)


def verificar_doi_crossref(doi: str) -> str:
    """Consulta o Crossref para verificar existência e metadados básicos do DOI."""
    d = _PREFIXO_DOI.sub("", _limpar_pontuacao_final(doi)).strip()
    if not _FORMATO_DOI.match(d):
        return f"DOI '{d}': formato inválido."

    url_api = f"https://api.crossref.org/works/{quote(d, safe='')}"
    try:
        resp = _requisitar_com_retry(lambda: requests.get(url_api, headers=HEADERS_HTTP, timeout=10))
    except requests.RequestException as exc:
        return f"DOI '{d}': falha temporária/rede ({exc.__class__.__name__}) — não conclusivo sobre existência."

    if resp.status_code == 404:
        return f"DOI '{d}': NÃO encontrado no Crossref (HTTP 404)."
    if resp.status_code != 200:
        return f"DOI '{d}': Crossref HTTP {resp.status_code}."

    msg = resp.json().get("message", {})
    titulo = (msg.get("title") or ["Título não informado"])[0]
    container = (msg.get("container-title") or [""])[0]
    ano = next(
        (
            str(partes[0][0])
            for campo in ("published-print", "published-online", "created")
            if (partes := msg.get(campo, {}).get("date-parts")) and partes[0]
        ),
        "",
    )
    extra = f" | Veículo: {container}" if container else ""
    ano_txt = f" | Ano: {ano}" if ano else ""
    return f"DOI '{d}': ENCONTRADO no Crossref -> Título: '{titulo}'{extra}{ano_txt}"


def verificar_url_http(url: str) -> str:
    """Testa conectividade HTTP/HTTPS de uma URL sem travar o fluxo."""
    u = _limpar_pontuacao_final(url)

    def consultar():
        resp = requests.head(u, headers=HEADERS_HTTP, timeout=10, allow_redirects=True)
        if resp.status_code in (401, 403, 405) or resp.status_code >= 500:
            resp = requests.get(u, headers=HEADERS_HTTP, timeout=12, allow_redirects=True, stream=True)
        resp.close()
        return resp

    try:
        resp = _requisitar_com_retry(consultar)
    except requests.exceptions.SSLError:
        try:
            resp = requests.get(u, headers=HEADERS_HTTP, timeout=12, allow_redirects=True, verify=False)
            return f"URL '{u}': acessível sem SSL (HTTP {resp.status_code})."
        except requests.RequestException as exc:
            return f"URL '{u}': erro SSL/rede ({exc.__class__.__name__}) — não prova inexistência."
    except requests.RequestException as exc:
        return f"URL '{u}': falha de conexão ({exc.__class__.__name__}) — não prova inexistência."

    redirecionou = f" -> {resp.url}" if resp.url != u else ""
    if 200 <= resp.status_code < 400:
        return f"URL '{u}': ACESSÍVEL (HTTP {resp.status_code}){redirecionou}."
    return f"URL '{u}': HTTP {resp.status_code}{redirecionou}."


def auditar_links_referencias(bloco_referencias: str, max_itens: int = 35) -> str:
    """Extrai DOIs e URLs de cada entrada e verifica via Crossref/HTTP."""
    entradas = [
        ln
        for ln in (l.strip() for l in bloco_referencias.split("\n"))
        if ln and not ln.startswith("---") and len(ln) > 25 and _TEM_LINK.search(ln)
    ][:max_itens]
    if not entradas:
        return "Nenhum DOI ou URL detectado."

    relatorio = []
    for idx, entrada in enumerate(entradas, start=1):
        dois = list(dict.fromkeys(_limpar_pontuacao_final(_PREFIXO_DOI.sub("", d)) for d in _DOI.findall(entrada)))
        urls = list(dict.fromkeys(_limpar_pontuacao_final(u) for u in _URL.findall(entrada)))
        if dois:
            urls = [u for u in urls if not _URL_DOI.match(u)]
        detalhes = [verificar_doi_crossref(d) for d in dois] + [verificar_url_http(u) for u in urls]
        if detalhes:
            trecho = entrada[:95] + ("..." if len(entrada) > 95 else "")
            relatorio.append(f"- Ref [{idx}] ({trecho}): " + " | ".join(detalhes))

    return "\n".join(relatorio) or "Nenhum DOI ou URL verificável."


# --- 4. SAÍDA: MARCAÇÃO VERMELHA E DOCX ---
def aplicar_marcacao_vermelha_markdown(texto: str) -> str:
    """Destaca em vermelho os alertas/erros no Streamlit (títulos ficam intactos)."""
    def destacar(linha: str) -> str:
        if re.match(r"^\s*#{1,3}\s+", linha):
            return linha
        return _MARCADORES_VERMELHOS.sub(
            lambda m: f'<span style="color:{COR_VERMELHA_HEX};font-weight:bold;">{m.group(0)}</span>',
            linha,
        )

    return "\n".join(destacar(l) for l in texto.split("\n"))


def _adicionar_texto_com_estilo(paragrafo, texto_linha: str):
    """Converte **negrito** e pinta de vermelho os trechos de alerta/erro."""
    for i, segmento in enumerate(_MARCADORES_VERMELHOS.split(texto_linha)):
        for parte in re.split(r"(\*\*.*?\*\*)", segmento):
            if not parte:
                continue
            negrito = parte.startswith("**") and parte.endswith("**") and len(parte) > 4
            run = paragrafo.add_run(parte[2:-2] if negrito else parte)
            run.bold = negrito or None
            if i % 2:
                run.font.color.rgb = COR_VERMELHA_RGB


def gerar_docx(conteudo: str, titulo: str) -> BytesIO:
    """Gera o relatório DOCX com títulos, listas, negrito e destaques em vermelho."""
    doc = Document()
    doc.add_heading(titulo, level=0)

    for linha in (l.strip() for l in conteudo.split("\n")):
        if not linha:
            continue
        if m := re.match(r"^(#{1,3})\s+(.*)", linha):
            doc.add_heading(m.group(2).replace("**", ""), level=len(m.group(1)))
        elif m := re.match(r"^[-*•]\s+(.*)", linha):
            _adicionar_texto_com_estilo(doc.add_paragraph(style="List Bullet"), m.group(1))
        else:
            _adicionar_texto_com_estilo(doc.add_paragraph(), linha)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


# --- 5. API GEMINI ---
def _chave_ordenacao_por_tamanho(nome_modelo: str, qtd_caracteres: int) -> tuple:
    """Ordena modelos conforme o tamanho do texto (banidos recebem versão -1)."""
    nome = nome_modelo.lower().replace("models/", "")
    if any(b in nome for b in ("embedding", "imagen", "veo", "lyria", "audio", "live", "tts", "image")):
        return (-1, 0, 0, 0, nome)

    versao = re.search(r"gemini-(\d+(?:\.\d+)?)", nome)
    eh_flash = int("flash" in nome)
    eh_lite = int("lite" in nome)
    estavel = int("preview" not in nome and "exp" not in nome)
    # Textos grandes priorizam flash completo; textos curtos, a versão lite
    preferencia = eh_lite if qtd_caracteres <= 12000 else eh_flash
    return (float(versao.group(1)) if versao else 0.0, estavel, eh_flash, preferencia, nome)


def listar_modelos_ordenados_por_caracteres(api_key: str, qtd_caracteres: int) -> list:
    cache_key = f"lista_modelos_{hash(api_key)}"
    if cache_key not in st.session_state:
        genai.configure(api_key=api_key)
        try:
            st.session_state[cache_key] = [
                m.name
                for m in genai.list_models()
                if "generateContent" in m.supported_generation_methods
                and _chave_ordenacao_por_tamanho(m.name, 0)[0] > 0
            ]
        except Exception:
            st.session_state[cache_key] = list(MODELOS_FALLBACK)

    candidatos = sorted(
        st.session_state[cache_key],
        key=lambda m: _chave_ordenacao_por_tamanho(m, qtd_caracteres),
        reverse=True,
    )
    return candidatos or ["models/gemini-2.5-flash"]


def tempo_restante_cooldown() -> int:
    ultimo = st.session_state.get("ultimo_uso_api", 0.0)
    return max(0, int(TEMPO_ESPERA_API - (time.time() - ultimo)))


def realizar_analise(prompt: str, api_key: str, modelo_selecionado: str, qtd_caracteres: int) -> str:
    """Ordena os modelos após a contagem de caracteres e faz fallback automático."""
    st.session_state["ultimo_uso_api"] = time.time()
    genai.configure(api_key=api_key)

    fila = listar_modelos_ordenados_por_caracteres(api_key, qtd_caracteres)
    auto = modelo_selecionado == MODELO_AUTO
    if not auto:
        fila = [modelo_selecionado] + [m for m in fila if m != modelo_selecionado]

    ultimo_erro = ""
    for idx, modelo in enumerate(fila):
        try:
            response = genai.GenerativeModel(modelo).generate_content(prompt)
            st.session_state["ultimo_uso_api"] = time.time()
            if response.text:
                aviso = (
                    f"\n\n> *Modelo utilizado após detecção de {qtd_caracteres:,} caracteres: `{modelo}`.*"
                    if idx > 0 or auto
                    else ""
                )
                return response.text + aviso
        except Exception as e:
            st.session_state["ultimo_uso_api"] = time.time()
            ultimo_erro = f"({modelo}): {e}"
            if any(s in ultimo_erro for s in ("429", "ResourceExhausted")) or "not found" in ultimo_erro.lower():
                continue
            return f"❌ Erro na API {ultimo_erro}"

    if "429" in ultimo_erro or "ResourceExhausted" in ultimo_erro:
        return (
            f"⚠️ **ERRO_COTA (429):** Limite de requisições/tokens atingido nos modelos testados "
            f"({qtd_caracteres:,} caracteres). Aguarde ~60s antes de tentar novamente."
        )
    return f"❌ Não foi possível concluir a análise. Último retorno: {ultimo_erro}"


# --- 6. INTERFACE ---
with st.sidebar:
    st.header("Configuração")
    api_key = st.text_input("🔑 API Key:", type="password") or st.secrets.get("GEMINI_API_KEY", "")
    modelo_escolhido = st.selectbox(
        "🤖 Modelo Gemini:",
        [MODELO_AUTO, "gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash-lite", "gemini-2.0-flash"],
    )
    if (espera := tempo_restante_cooldown()) > 0:
        st.warning(f"⏳ Aguarde ~{espera}s antes da próxima chamada.")
    else:
        st.caption(f"🟢 Pronta (aguarde ~{TEMPO_ESPERA_API}s entre chamadas).")
    if st.button("🧹 Limpar Sessão"):
        st.session_state.clear()
        st.rerun()

if not api_key:
    st.info("👈 Por favor, insira sua API Key na lateral para ativar o sistema.")
    st.stop()


def rodar_analise(chave: str, botao: str, spinner: str, montar_prompt, qtd_chars: int, titulo: str, arquivo: str):
    """Padrão comum das três abas: botão, cooldown, chamada à API, exibição e download.
    O resultado fica em session_state, então não some quando o download recarrega a página."""
    if st.button(botao):
        if (restante := tempo_restante_cooldown()) > 0:
            st.warning(f"⏳ Aguarde **{restante}s** antes de enviar nova requisição.")
        else:
            with st.spinner(spinner):
                st.session_state[chave] = realizar_analise(montar_prompt(), api_key, modelo_escolhido, qtd_chars)
    if chave in st.session_state:
        res = st.session_state[chave]
        st.markdown(aplicar_marcacao_vermelha_markdown(res), unsafe_allow_html=True)
        st.download_button("📥 Baixar Relatório", gerar_docx(res, titulo), arquivo, key=f"dl_{chave}")


artigo_file = st.file_uploader("📂 Subir Artigo para Revisão (DOCX)", type="docx")

if artigo_file:
    try:
        total_chars, blocos = processar_artigo(artigo_file.getvalue())
    except Exception as e:
        st.error(f"Erro ao processar DOCX: {e}")
        st.stop()
    if blocos is None:
        st.warning("⚠️ Nenhum texto foi extraído do arquivo DOCX.")
        st.stop()

    st.success(f"✅ Artigo '{artigo_file.name}' carregado! ({total_chars:,} caracteres extraídos)")
    if not blocos["referencias_encontradas"]:
        st.caption(
            "ℹ️ Cabeçalho isolado de 'Referências' não identificado explicitamente; "
            "usando o trecho final do documento."
        )

    sufixo = artigo_file.name
    tab1, tab2, tab3 = st.tabs(["📐 Maquetação & Forma", "✍️ Gramática & Citações", "📚 Referências (ABNT)"])

    with tab1:
        st.subheader("Análise de Maquetação e Identidade Visual")
        rodar_analise(
            f"res_maq_{sufixo}",
            "Executar Análise de Forma",
            "Conferindo normas, tipologia e ilustrações...",
            lambda: (
                "Aja como Editor de Layout da Revista Encontros Bibli (sem nomes pessoais inventados). "
                "Analise conforme o Tutorial 10/04/2025:\n"
                "1. TIPOLOGIA (início): verificar Artigo original, Artigo de dados, Ensaio ou Estudo de casos (traduzido se EN/ES).\n"
                "2. FORMATO CORPO: lembrar texto justificado, recuo 1,25cm e espaçamento 1,5 (indicando o que não é visível em texto puro).\n"
                "3. ILUSTRAÇÕES (Tabelas, Quadros e Figuras): verificar chamada no texto antes de aparecer, Título ACIMA e Fonte ABAIXO.\n"
                "4. TÍTULOS: principal (Arial Black 16, MAIÚSCULO), EN (Arial 10, minúsculo, Negrito).\n"
                "5. METADADOS: remover 'uso exclusivo'; palavras-chave separadas por PONTO (.).\n"
                "Não invente ausência de elementos presentes no texto abaixo.\n"
                f"\n{blocos['maquetacao']}"
            ),
            blocos["caracteres_maquetacao"],
            "Revisao_Maquetacao",
            "maquetacao.docx",
        )

    with tab2:
        st.subheader("Revisão Linguística e Cruzamento de Citações")
        rodar_analise(
            f"res_cit_{sufixo}",
            "Executar Revisão e Cruzamento",
            "Analisando gramática e cruzando referências...",
            lambda: (
                "Aja como revisor acadêmico da Encontros Bibli (sem nomes pessoais inventados). "
                "Analise NBR 10520 e Gramática no idioma do manuscrito:\n"
                "1. CITAÇÕES: >3 linhas exigem recuo 4cm, Arial 10, sem aspas; 'et al.' em itálico.\n"
                "2. CRUZAMENTO (TEXTO x REFERÊNCIAS): liste autores citados no corpo ausentes nas referências e referências não citadas no corpo.\n"
                "3. GRAMÁTICA E ESTILO: aponte eventuais desvios no idioma do artigo.\n"
                f"\n{blocos['gramatica']}"
            ),
            blocos["caracteres_gramatica"],
            "Revisao_Citacoes",
            "gramatica_e_citacoes.docx",
        )

    with tab3:
        st.subheader("Auditoria de Referências (Apenas Itens com Problemas)")
        st.info(
            f"📏 Tamanho detectado na seção de Referências: **{blocos['caracteres_ref_exatos']:,}** caracteres "
            f"(lote integral sem redução de tamanho, limitado apenas a {LIMITE_REF:,} chars de segurança)."
        )
        if blocos["referencias_truncadas"]:
            st.warning(f"⚠️ A seção ultrapassou {LIMITE_REF:,} caracteres; este lote analisa os primeiros {LIMITE_REF:,} caracteres.")
        if (espera := tempo_restante_cooldown()) > 0:
            st.warning(f"⏳ Aguarde **{espera}s** antes de clicar em Auditar Referências.")

        def prompt_referencias() -> str:
            hoje = datetime.now().strftime("%d/%m/%Y")
            diagnostico = auditar_links_referencias(blocos["referencias"], max_itens=35)
            return (
                f"Bibliotecário UFSC / Encontros Bibli (sem nomes inventados). Data atual: {hoje}.\n"
                "ESCOPO: Audite o lote integral de Referências abaixo, mas RETORNE APENAS as referências que tenham algum problema ou alerta. "
                "NÃO liste nem comente as referências que estiverem corretas/sem problemas.\n"
                "PROIBIÇÃO: NÃO reescreva, numere, reordene ou altere o texto original das referências.\n"
                f"REGRAS: Datas <= {hoje} não são futuras (acesso deve ser >= publicação, salvo ahead of print). "
                "Falha de rede/timeout isolada NÃO prova inexistência nem invenção; use o diagnóstico HTTP/Crossref abaixo como evidência.\n\n"
                "Para CADA referência com problema, informe de forma curta e objetiva:\n"
                "- Referência (trecho inicial/autoria para identificar).\n"
                "- Onde está o problema: [Inconsistência / indício suspeito] ou [Não confirmável sem consulta externa] — aponte o campo exato "
                "(título/veículo, DOI, URL, local/editora/ano, livro/capítulo, legislação, cronologia ou indício de obra/veículo inexistente/fictício).\n\n"
                "Ao final, escreva apenas um RESUMO CURTO com a quantidade de referências com problema e os principais alertas.\n"
                f"\n--- DIAGNÓSTICO REDE/CROSSREF ---\n{diagnostico}\n"
                f"\n--- REFERÊNCIAS ---\n{blocos['referencias']}"
            )

        rodar_analise(
            f"res_ref_{sufixo}",
            "Auditar Referências",
            "Verificando DOIs/URLs e apontando apenas referências com problemas...",
            prompt_referencias,
            blocos["caracteres_ref_exatos"],
            "Auditoria_Referencias",
            "referencias.docx",
        )
