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

COR_VERMELHA_HEX = "#c62828"
COR_VERMELHA_RGB = RGBColor(0xC6, 0x28, 0x28)
TEMPO_ESPERA_API = 60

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
    [data-testid="stSidebar"] label,
    [data-testid="stSidebar"] p,
    [data-testid="stSidebar"] span,
    [data-testid="stSidebar"] h1,
    [data-testid="stSidebar"] h2,
    [data-testid="stSidebar"] h3,
    [data-testid="stSidebar"] .stMarkdown {
        color: white !important;
    }

    /* Garante leitura nítida em inputs, selects e caixas de texto na sidebar */
    [data-testid="stSidebar"] input,
    [data-testid="stSidebar"] textarea,
    [data-testid="stSidebar"] [data-baseweb="select"] > div,
    [data-testid="stSidebar"] [data-baseweb="input"] > div {
        background-color: #ffffff !important;
        color: #222222 !important;
    }
    [data-testid="stSidebar"] [data-baseweb="select"] span,
    [data-testid="stSidebar"] [data-baseweb="select"] input,
    [data-testid="stSidebar"] [data-baseweb="select"] svg {
        color: #222222 !important;
        fill: #222222 !important;
    }
    [data-baseweb="popover"] li,
    [role="option"] {
        background-color: #ffffff !important;
        color: #222222 !important;
    }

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

HEADERS_HTTP = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}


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
    """Localiza o início da seção de Referências quando o título está em uma linha isolada."""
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


def localizar_fim_referencias(texto_a_partir_ref: str) -> int:
    """Se houver próxima seção isolada após Referências (ex.: Notas, Apêndice, Anexo), delimita o fim."""
    padrao_proxima_secao = re.compile(
        r"^\s*(?:#+\s*)?(?:\d+[\.\s]+)?(?:notas(?:\s+de\s+fim)?|ap[êe]ndice|anexo|gloss[áa]rio|agradecimentos)\s*$",
        re.IGNORECASE | re.MULTILINE,
    )
    linhas_break = texto_a_partir_ref.find("\n")
    inicio_busca = linhas_break + 1 if linhas_break != -1 else 0
    match = padrao_proxima_secao.search(texto_a_partir_ref, pos=inicio_busca)
    if match:
        return match.start()
    return len(texto_a_partir_ref)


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
    """Monta trechos direcionados para cada aba preservando o lote integral de Referências."""
    idx_ref = localizar_indice_referencias(texto)

    abertura = texto[:12000]
    ilustracoes = extrair_contexto_ilustracoes(texto)
    bloco_maquetacao = (
        f"--- ABERTURA E METADADOS DO ARTIGO ---\n{abertura}\n\n"
        f"--- OCORRÊNCIAS DE FIGURAS, TABELAS, QUADROS E FONTES NO ARTIGO INTEIRO ---\n"
        f"{ilustracoes if ilustracoes else 'Nenhuma legenda/menção explícita detectada automaticamente.'}"
    )

    if idx_ref != -1:
        trecho_ref_bruto = texto[idx_ref:]
        fim_ref = localizar_fim_referencias(trecho_ref_bruto)
        secao_ref_exata = trecho_ref_bruto[:fim_ref].strip()
        caracteres_ref_exatos = len(secao_ref_exata)
        bloco_referencias = secao_ref_exata[:30000]
        referencias_truncadas = len(secao_ref_exata) > 30000
        corpo_completo = texto[:idx_ref][:65000]
        bloco_gramatica_cruzamento = (
            f"--- CORPO COMPLETO DO ARTIGO (ATÉ AS REFERÊNCIAS) ---\n{corpo_completo}\n\n"
            f"--- LISTA COMPLETA DE REFERÊNCIAS ---\n{secao_ref_exata[:25000]}"
        )
    else:
        secao_ref_exata = texto[-15000:].strip() if len(texto) > 15000 else texto.strip()
        caracteres_ref_exatos = len(secao_ref_exata)
        bloco_referencias = secao_ref_exata[:30000]
        referencias_truncadas = len(secao_ref_exata) > 30000
        corpo_completo = texto[:65000]
        bloco_gramatica_cruzamento = (
            f"--- TEXTO DO ARTIGO ---\n{corpo_completo}\n\n"
            f"--- TRECHO FINAL (REFERÊNCIAS) ---\n{secao_ref_exata[:25000]}"
        )

    return {
        "maquetacao": bloco_maquetacao,
        "gramatica": bloco_gramatica_cruzamento,
        "referencias": bloco_referencias,
        "caracteres_maquetacao": len(bloco_maquetacao),
        "caracteres_gramatica": len(bloco_gramatica_cruzamento),
        "caracteres_ref_exatos": caracteres_ref_exatos,
        "referencias_encontradas": idx_ref != -1,
        "referencias_truncadas": referencias_truncadas,
    }


def _limpar_pontuacao_final(texto_url: str) -> str:
    """Remove pontuação final típica colada em URLs/DOIs no fim de frases."""
    return texto_url.rstrip(".,;)]\"'")


def verificar_doi_crossref(doi: str) -> str:
    """Consulta a API do Crossref para verificar existência e metadados básicos do DOI."""
    doi_limpo = _limpar_pontuacao_final(doi)
    doi_limpo = re.sub(
        r"^https?://(?:dx\.)?doi\.org/", "", doi_limpo, flags=re.IGNORECASE
    ).strip()
    if not re.match(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$", doi_limpo):
        return f"DOI '{doi_limpo}': formato inválido."

    url_api = f"https://api.crossref.org/works/{quote(doi_limpo, safe='')}"
    for tentativa in range(2):
        try:
            resp = requests.get(url_api, headers=HEADERS_HTTP, timeout=10)
            if resp.status_code == 200:
                msg = resp.json().get("message", {})
                titulos = msg.get("title") or []
                titulo_api = titulos[0] if titulos else "Título não informado"
                container = (msg.get("container-title") or [""])[0]
                ano_api = ""
                for campo in ("published-print", "published-online", "created"):
                    partes_data = msg.get(campo, {}).get("date-parts", [])
                    if partes_data and partes_data[0]:
                        ano_api = str(partes_data[0][0])
                        break
                extra = f" | Veículo: {container}" if container else ""
                ano_txt = f" | Ano: {ano_api}" if ano_api else ""
                return (
                    f"DOI '{doi_limpo}': ENCONTRADO no Crossref -> "
                    f"Título: '{titulo_api}'{extra}{ano_txt}"
                )
            if resp.status_code == 404:
                return f"DOI '{doi_limpo}': NÃO encontrado no Crossref (HTTP 404)."
            return f"DOI '{doi_limpo}': Crossref HTTP {resp.status_code}."
        except requests.RequestException as exc:
            if tentativa == 0:
                time.sleep(1.5)
                continue
            return (
                f"DOI '{doi_limpo}': falha temporária/rede ({exc.__class__.__name__}) — "
                f"não conclusivo sobre existência."
            )


def verificar_url_http(url: str) -> str:
    """Testa conectividade HTTP/HTTPS de uma URL evitando travar o fluxo."""
    url_limpa = _limpar_pontuacao_final(url)
    for tentativa in range(2):
        try:
            resp = requests.head(
                url_limpa, headers=HEADERS_HTTP, timeout=10, allow_redirects=True
            )
            if resp.status_code in (401, 403, 405) or resp.status_code >= 500:
                resp = requests.get(
                    url_limpa,
                    headers=HEADERS_HTTP,
                    timeout=12,
                    allow_redirects=True,
                    stream=True,
                )
            final_url = resp.url
            redirecionou = f" -> {final_url}" if final_url != url_limpa else ""
            if 200 <= resp.status_code < 400:
                return f"URL '{url_limpa}': ACESSÍVEL (HTTP {resp.status_code}){redirecionou}."
            return f"URL '{url_limpa}': HTTP {resp.status_code}{redirecionou}."
        except requests.exceptions.SSLError:
            try:
                resp = requests.get(
                    url_limpa,
                    headers=HEADERS_HTTP,
                    timeout=12,
                    allow_redirects=True,
                    verify=False,
                )
                return f"URL '{url_limpa}': acessível sem SSL (HTTP {resp.status_code})."
            except requests.RequestException as exc2:
                return f"URL '{url_limpa}': erro SSL/rede ({exc2.__class__.__name__}) — não prova inexistência."
        except requests.RequestException as exc:
            if tentativa == 0:
                time.sleep(1.5)
                continue
            return f"URL '{url_limpa}': falha de conexão ({exc.__class__.__name__}) — não prova inexistência."


def auditar_links_referencias(bloco_referencias: str, max_itens: int = 35) -> str:
    """Extrai DOIs e URLs das entradas de referência e verifica via HTTP/Crossref."""
    linhas = [ln.strip() for ln in bloco_referencias.split("\n") if ln.strip()]
    entradas = [
        ln
        for ln in linhas
        if not ln.startswith("---")
        and len(ln) > 25
        and re.search(r"https?://|10\.\d{4,9}/", ln)
    ][:max_itens]

    if not entradas:
        return "Nenhum DOI ou URL detectado."

    relatorio_linhas = []
    for idx, entrada in enumerate(entradas, start=1):
        dois = re.findall(
            r"(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/[^\s<>\"']+",
            entrada,
            flags=re.IGNORECASE,
        )
        urls = re.findall(r"https?://[^\s<>\"']+", entrada)

        dois_unicos = []
        for d in dois:
            d_clean = _limpar_pontuacao_final(
                re.sub(r"^https?://(?:dx\.)?doi\.org/", "", d, flags=re.IGNORECASE)
            )
            if d_clean not in dois_unicos:
                dois_unicos.append(d_clean)

        urls_unicas = []
        for u in urls:
            u_clean = _limpar_pontuacao_final(u)
            if (
                re.match(r"^https?://(?:dx\.)?doi\.org/10\.", u_clean, flags=re.IGNORECASE)
                and dois_unicos
            ):
                continue
            if u_clean not in urls_unicas:
                urls_unicas.append(u_clean)

        trecho_ref = entrada[:95] + ("..." if len(entrada) > 95 else "")
        detalhes = []
        for d_clean in dois_unicos:
            detalhes.append(verificar_doi_crossref(d_clean))
        for u_clean in urls_unicas:
            detalhes.append(verificar_url_http(u_clean))

        if detalhes:
            relatorio_linhas.append(
                f"- Ref [{idx}] ({trecho_ref}): " + " | ".join(detalhes)
            )

    return "\n".join(relatorio_linhas) if relatorio_linhas else "Nenhum DOI ou URL verificável."


_PADRAO_MARCADORES_VERMELHOS = re.compile(
    r"(\[Inconsistência / indício suspeito\]|"
    r"\[Não confirmável sem consulta externa\]|"
    r"\[Problema / alerta\]|"
    r"NÃO encontrado no Crossref \(HTTP 404\)|"
    r"formato inválido|"
    r"falha de conexão \([^)]+\)[^.\n]*|"
    r"falha temporária/rede[^.\n]*|"
    r"erro SSL/rede[^.\n]*|"
    r"HTTP (?:4\d\d|5\d\d)[^.\n]*)",
    re.IGNORECASE,
)


def aplicar_marcacao_vermelha_markdown(texto: str) -> str:
    """Destaca em vermelho (#c62828) trechos críticos de alerta/erro para exibição no Streamlit."""
    linhas_processadas = []
    for linha in texto.split("\n"):
        if re.match(r"^\s*#{1,3}\s+", linha):
            linhas_processadas.append(linha)
            continue
        nova_linha = _PADRAO_MARCADORES_VERMELHOS.sub(
            lambda m: f'<span style="color:{COR_VERMELHA_HEX};font-weight:bold;">{m.group(0)}</span>',
            linha,
        )
        linhas_processadas.append(nova_linha)
    return "\n".join(linhas_processadas)


def _adicionar_run_formatado(paragrafo, texto_trecho: str, vermelho: bool = False):
    """Divide trechos com **negrito** e aplica cor vermelha quando indicado."""
    partes = re.split(r"(\*\*.*?\*\*)", texto_trecho)
    for parte in partes:
        if not parte:
            continue
        if parte.startswith("**") and parte.endswith("**") and len(parte) > 4:
            run = paragrafo.add_run(parte[2:-2])
            run.bold = True
        else:
            run = paragrafo.add_run(parte)
        if vermelho:
            run.font.color.rgb = COR_VERMELHA_RGB


def _adicionar_texto_com_estilo(paragrafo, texto_linha: str):
    """Converte **negrito** e destaca em vermelho trechos de alerta/erro no DOCX."""
    marcada = _PADRAO_MARCADORES_VERMELHOS.sub(
        lambda m: f"[[RED]]{m.group(0)}[[/RED]]", texto_linha
    )
    segmentos = re.split(r"(\[\[RED\]\].*?\[\[/RED\]\])", marcada)
    for seg in segmentos:
        if not seg:
            continue
        if seg.startswith("[[RED]]") and seg.endswith("[[/RED]]"):
            _adicionar_run_formatado(paragrafo, seg[7:-8], vermelho=True)
        else:
            _adicionar_run_formatado(paragrafo, seg, vermelho=False)


def gerar_docx(conteudo: str, titulo: str) -> BytesIO:
    """Gera relatório DOCX com títulos, listas, negrito e destaques em vermelho."""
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
            _adicionar_texto_com_estilo(p, texto_item)
        else:
            p = doc.add_paragraph()
            _adicionar_texto_com_estilo(p, linha)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def _chave_ordenacao_por_tamanho(nome_modelo: str, qtd_caracteres: int) -> tuple:
    """Ordena modelos disponíveis de acordo com o tamanho do texto detectado."""
    nome = nome_modelo.lower().replace("models/", "")
    if any(
        banido in nome
        for banido in ("embedding", "imagen", "veo", "lyria", "audio", "live", "tts", "image")
    ):
        return (-1, 0, 0, 0, nome)

    match_ver = re.search(r"gemini-(\d+(?:\.\d+)?)", nome)
    versao_num = float(match_ver.group(1)) if match_ver else 0.0

    eh_flash = 1 if "flash" in nome else 0
    eh_lite = 1 if "lite" in nome else 0
    nao_preview = 1 if "preview" not in nome and "exp" not in nome else 0

    # Para textos grandes (> 25.000 chars), prioriza flash completo; para textos menores, prioriza lite/flash leve
    preferencia_porte = eh_lite if qtd_caracteres <= 12000 else eh_flash

    return (versao_num, nao_preview, eh_flash, preferencia_porte, nome)


def listar_modelos_ordenados_por_caracteres(api_key: str, qtd_caracteres: int) -> list:
    """Lista modelos compatíveis ordenados após a detecção da quantidade de caracteres."""
    cache_key = f"lista_modelos_{hash(api_key)}"
    if cache_key not in st.session_state:
        genai.configure(api_key=api_key)
        try:
            modelos = [
                m.name
                for m in genai.list_models()
                if "generateContent" in m.supported_generation_methods
            ]
            st.session_state[cache_key] = [
                m for m in modelos if _chave_ordenacao_por_tamanho(m, 0)[0] > 0
            ]
        except Exception:
            st.session_state[cache_key] = [
                "models/gemini-2.5-flash-lite",
                "models/gemini-2.5-flash",
                "models/gemini-2.0-flash-lite",
                "models/gemini-2.0-flash",
            ]

    candidatos = list(st.session_state[cache_key])
    candidatos.sort(
        key=lambda m: _chave_ordenacao_por_tamanho(m, qtd_caracteres),
        reverse=True,
    )
    return candidatos or ["models/gemini-2.5-flash"]


def tempo_restante_cooldown() -> int:
    """Retorna quantos segundos ainda faltam para liberar uma nova requisição à API."""
    ultimo = st.session_state.get("ultimo_uso_api", 0.0)
    restante = int(TEMPO_ESPERA_API - (time.time() - ultimo))
    return max(0, restante)


def realizar_analise(
    prompt: str,
    api_key: str,
    modelo_selecionado: str,
    qtd_caracteres: int,
) -> str:
    """Escolhe/ordena o modelo após a contagem de caracteres e faz fallback automático se necessário."""
    st.session_state["ultimo_uso_api"] = time.time()
    genai.configure(api_key=api_key)

    modelos_ordenados = listar_modelos_ordenados_por_caracteres(api_key, qtd_caracteres)
    if modelo_selecionado != "Automático (após contagem de caracteres)":
        fila_modelos = [modelo_selecionado] + [
            m for m in modelos_ordenados if m != modelo_selecionado
        ]
    else:
        fila_modelos = modelos_ordenados

    ultimo_erro = ""
    for idx, modelo_atual in enumerate(fila_modelos):
        try:
            model = genai.GenerativeModel(modelo_atual)
            response = model.generate_content(prompt)
            st.session_state["ultimo_uso_api"] = time.time()
            if response.text:
                aviso_fallback = (
                    f"\n\n> *Modelo utilizado após detecção de {qtd_caracteres:,} caracteres: `{modelo_atual}`.*"
                    if idx > 0 or modelo_selecionado == "Automático (após contagem de caracteres)"
                    else ""
                )
                return response.text + aviso_fallback
        except Exception as e:
            erro_str = str(e)
            st.session_state["ultimo_uso_api"] = time.time()
            ultimo_erro = f"({modelo_atual}): {erro_str}"
            if "429" in erro_str or "ResourceExhausted" in erro_str or "not found" in erro_str.lower():
                continue
            return f"❌ Erro na API {ultimo_erro}"

    if "429" in ultimo_erro or "ResourceExhausted" in ultimo_erro:
        return (
            f"⚠️ **ERRO_COTA (429):** Limite de requisições/tokens atingido nos modelos testados "
            f"({qtd_caracteres:,} caracteres). Aguarde ~60s antes de tentar novamente."
        )
    return f"❌ Não foi possível concluir a análise. Último retorno: {ultimo_erro}"


# --- 5. INTERFACE ---
with st.sidebar:
    st.header("Configuração")
    api_key_input = st.text_input("🔑 API Key:", type="password")
    api_key = api_key_input if api_key_input else st.secrets.get("GEMINI_API_KEY", "")

    modelo_escolhido = st.selectbox(
        "🤖 Modelo Gemini:",
        options=[
            "Automático (após contagem de caracteres)",
            "gemini-2.5-flash-lite",
            "gemini-2.5-flash",
            "gemini-2.0-flash-lite",
            "gemini-2.0-flash",
        ],
        index=0,
    )

    restante_sidebar = tempo_restante_cooldown()
    if restante_sidebar > 0:
        st.warning(f"⏳ Aguarde ~{restante_sidebar}s antes da próxima chamada.")
    else:
        st.caption(f"🟢 Pronta (aguarde ~{TEMPO_ESPERA_API}s entre chamadas).")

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
                    "ℹ️ Cabeçalho isolado de 'Referências' não identificado explicitamente; "
                    "usando o trecho final do documento."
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
            restante = tempo_restante_cooldown()
            if restante > 0:
                st.warning(f"⏳ Aguarde **{restante}s** antes de enviar nova requisição.")
                st.stop()
            with st.spinner("Conferindo normas, tipologia e ilustrações..."):
                qtd_chars = blocos["caracteres_maquetacao"]
                prompt = (
                    "Aja como Editor de Layout da Revista Encontros Bibli (sem nomes pessoais inventados). "
                    "Analise conforme o Tutorial 10/04/2025:\n"
                    "1. TIPOLOGIA (início): verificar Artigo original, Artigo de dados, Ensaio ou Estudo de casos (traduzido se EN/ES).\n"
                    "2. FORMATO CORPO: lembrar texto justificado, recuo 1,25cm e espaçamento 1,5 (indicando o que não é visível em texto puro).\n"
                    "3. ILUSTRAÇÕES (Tabelas, Quadros e Figuras): verificar chamada no texto antes de aparecer, Título ACIMA e Fonte ABAIXO.\n"
                    "4. TÍTULOS: principal (Arial Black 16, MAIÚSCULO), EN (Arial 10, minúsculo, Negrito).\n"
                    "5. METADADOS: remover 'uso exclusivo'; palavras-chave separadas por PONTO (.).\n"
                    "Não invente ausência de elementos presentes no texto abaixo.\n"
                    f"\n{blocos['maquetacao']}"
                )
                res = realizar_analise(prompt, api_key, modelo_escolhido, qtd_chars)
                st.markdown(aplicar_marcacao_vermelha_markdown(res), unsafe_allow_html=True)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Revisao_Maquetacao"),
                    "maquetacao.docx",
                )

    with tab2:
        st.subheader("Revisão Linguística e Cruzamento de Citações")
        if st.button("Executar Revisão e Cruzamento"):
            restante = tempo_restante_cooldown()
            if restante > 0:
                st.warning(f"⏳ Aguarde **{restante}s** antes de enviar nova requisição.")
                st.stop()
            with st.spinner("Analisando gramática e cruzando referências..."):
                qtd_chars = blocos["caracteres_gramatica"]
                prompt = (
                    "Aja como revisor acadêmico da Encontros Bibli (sem nomes pessoais inventados). "
                    "Analise NBR 10520 e Gramática no idioma do manuscrito:\n"
                    "1. CITAÇÕES: >3 linhas exigem recuo 4cm, Arial 10, sem aspas; 'et al.' em itálico.\n"
                    "2. CRUZAMENTO (TEXTO x REFERÊNCIAS): liste autores citados no corpo ausentes nas referências e referências não citadas no corpo.\n"
                    "3. GRAMÁTICA E ESTILO: aponte eventuais desvios no idioma do artigo.\n"
                    f"\n{blocos['gramatica']}"
                )
                res = realizar_analise(prompt, api_key, modelo_escolhido, qtd_chars)
                st.markdown(aplicar_marcacao_vermelha_markdown(res), unsafe_allow_html=True)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Revisao_Citacoes"),
                    "gramatica_e_citacoes.docx",
                )

    with tab3:
        st.subheader("Auditoria de Referências (Apenas Itens com Problemas)")
        qtd_ref_chars = blocos["caracteres_ref_exatos"]
        st.info(
            f"📏 Tamanho detectado na seção de Referências: **{qtd_ref_chars:,}** caracteres "
            f"(lote integral sem redução de tamanho, limitado apenas a 30.000 chars de segurança)."
        )

        if blocos["referencias_truncadas"]:
            st.warning(
                "⚠️ A seção ultrapassou 30.000 caracteres; este lote analisa os primeiros 30.000 caracteres."
            )

        restante_tab3 = tempo_restante_cooldown()
        if restante_tab3 > 0:
            st.warning(
                f"⏳ Aguarde **{restante_tab3}s** antes de clicar em Auditar Referências."
            )

        if st.button("Auditar Referências"):
            restante = tempo_restante_cooldown()
            if restante > 0:
                st.warning(f"⏳ Aguarde **{restante}s** antes de enviar nova requisição.")
                st.stop()

            data_hoje = datetime.now().strftime("%d/%m/%Y")
            with st.spinner("Verificando DOIs/URLs e apontando apenas referências com problemas..."):
                diagnostico_links = auditar_links_referencias(
                    blocos["referencias"], max_itens=35
                )
                prompt = (
                    f"Bibliotecário UFSC / Encontros Bibli (sem nomes inventados). Data atual: {data_hoje}.\n"
                    "ESCOPO: Audite o lote integral de Referências abaixo, mas RETORNE APENAS as referências que tenham algum problema ou alerta. "
                    "NÃO liste nem comente as referências que estiverem corretas/sem problemas.\n"
                    "PROIBIÇÃO: NÃO reescreva, numere, reordene ou altere o texto original das referências.\n"
                    f"REGRAS: Datas <= {data_hoje} não são futuras (acesso deve ser >= publicação, salvo ahead of print). "
                    "Falha de rede/timeout isolada NÃO prova inexistência nem invenção; use o diagnóstico HTTP/Crossref abaixo como evidência.\n\n"
                    "Para CADA referência com problema, informe de forma curta e objetiva:\n"
                    "- Referência (trecho inicial/autoria para identificar).\n"
                    "- Onde está o problema: [Inconsistência / indício suspeito] ou [Não confirmável sem consulta externa] — aponte o campo exato "
                    "(título/veículo, DOI, URL, local/editora/ano, livro/capítulo, legislação, cronologia ou indício de obra/veículo inexistente/fictício).\n\n"
                    "Ao final, escreva apenas um RESUMO CURTO com a quantidade de referências com problema e os principais alertas.\n"
                    f"\n--- DIAGNÓSTICO REDE/CROSSREF ---\n{diagnostico_links}\n"
                    f"\n--- REFERÊNCIAS ---\n{blocos['referencias']}"
                )
                res = realizar_analise(prompt, api_key, modelo_escolhido, qtd_ref_chars)
                st.markdown(aplicar_marcacao_vermelha_markdown(res), unsafe_allow_html=True)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Auditoria_Referencias"),
                    "referencias.docx",
                )
