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
    .alerta-vermelho { color: #c62828; font-weight: 600; }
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
    """Monta trechos direcionados para cada aba, mantendo Referências isoladas."""
    idx_ref = localizar_indice_referencias(texto)

    abertura = texto[:10000]
    ilustracoes = extrair_contexto_ilustracoes(texto)
    bloco_maquetacao = (
        f"--- ABERTURA E METADADOS DO ARTIGO ---\n{abertura}\n\n"
        f"--- OCORRÊNCIAS DE FIGURAS, TABELAS, QUADROS E FONTES NO ARTIGO INTEIRO ---\n"
        f"{ilustracoes if ilustracoes else 'Nenhuma legenda/menção explícita detectada automaticamente.'}"
    )

    if idx_ref != -1:
        # Apenas a seção de Referências (sem o corpo do artigo)
        bloco_referencias = texto[idx_ref : idx_ref + 16000]
        corpo_completo = texto[:idx_ref][:50000]
        bloco_gramatica_cruzamento = (
            f"--- CORPO DO ARTIGO (ATÉ AS REFERÊNCIAS) ---\n{corpo_completo}\n\n"
            f"--- LISTA DE REFERÊNCIAS ---\n{bloco_referencias}"
        )
    else:
        bloco_referencias = texto[-14000:] if len(texto) > 14000 else texto
        corpo_completo = texto[:50000]
        bloco_gramatica_cruzamento = (
            f"--- TEXTO DO ARTIGO ---\n{corpo_completo}\n\n"
            f"--- TRECHO FINAL ---\n{bloco_referencias}"
        )

    return {
        "maquetacao": bloco_maquetacao,
        "gramatica": bloco_gramatica_cruzamento,
        "referencias": bloco_referencias,
        "referencias_encontradas": idx_ref != -1,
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
        return f"DOI '{doi_limpo}': formato sintático inválido."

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
                extra = f" | Periódico/Obra: {container}" if container else ""
                ano_txt = f" | Ano: {ano_api}" if ano_api else ""
                return (
                    f"DOI '{doi_limpo}': ENCONTRADO no Crossref -> "
                    f"Título registrado: '{titulo_api}'{extra}{ano_txt}"
                )
            if resp.status_code == 404:
                return f"DOI '{doi_limpo}': NÃO encontrado no Crossref (HTTP 404)."
            return (
                f"DOI '{doi_limpo}': resposta inesperada do Crossref (HTTP {resp.status_code})."
            )
        except requests.RequestException as exc:
            if tentativa == 0:
                time.sleep(1.5)
                continue
            return (
                f"DOI '{doi_limpo}': falha temporária/rede na consulta "
                f"({exc.__class__.__name__}) — não conclusivo sobre existência."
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
            redirecionou = (
                f" -> redirecionou para {final_url}" if final_url != url_limpa else ""
            )
            if 200 <= resp.status_code < 400:
                return f"URL '{url_limpa}': ACESSÍVEL (HTTP {resp.status_code}){redirecionou}."
            return f"URL '{url_limpa}': retornou HTTP {resp.status_code}{redirecionou}."
        except requests.exceptions.SSLError:
            try:
                resp = requests.get(
                    url_limpa,
                    headers=HEADERS_HTTP,
                    timeout=12,
                    allow_redirects=True,
                    verify=False,
                )
                return (
                    f"URL '{url_limpa}': acessível apenas sem verificação SSL "
                    f"(HTTP {resp.status_code})."
                )
            except requests.RequestException as exc2:
                return (
                    f"URL '{url_limpa}': erro SSL/rede ({exc2.__class__.__name__}) — "
                    f"pode refletir bloqueio ou servidor antigo."
                )
        except requests.RequestException as exc:
            if tentativa == 0:
                time.sleep(1.5)
                continue
            return (
                f"URL '{url_limpa}': falha de conexão ({exc.__class__.__name__}) — "
                f"pode ser timeout/bloqueio de rede/servidor antigo, não prova inexistência."
            )


def auditar_links_referencias(bloco_referencias: str, max_itens: int = 25) -> str:
    """Extrai DOIs e URLs das linhas/entradas de referência e verifica via HTTP/Crossref."""
    linhas = [ln.strip() for ln in bloco_referencias.split("\n") if ln.strip()]
    entradas = [
        ln
        for ln in linhas
        if not ln.startswith("---")
        and len(ln) > 25
        and re.search(r"https?://|10\.\d{4,9}/", ln)
    ][:max_itens]

    if not entradas:
        return "Nenhum DOI ou URL detectado automaticamente nas referências."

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

        trecho_ref = entrada[:110] + ("..." if len(entrada) > 110 else "")
        detalhes = []
        for d_clean in dois_unicos:
            detalhes.append(verificar_doi_crossref(d_clean))
        for u_clean in urls_unicas:
            detalhes.append(verificar_url_http(u_clean))

        if detalhes:
            relatorio_linhas.append(
                f"- Referência [{idx}] ({trecho_ref}): " + " | ".join(detalhes)
            )

    return (
        "\n".join(relatorio_linhas)
        if relatorio_linhas
        else "Nenhum DOI ou URL verificável encontrado."
    )


_PADRAO_MARCADORES_VERMELHOS = re.compile(
    r"(\[Inconsistência / indício suspeito\]|"
    r"\[Não confirmável sem consulta externa\]|"
    r"NÃO encontrado no Crossref \(HTTP 404\)|"
    r"formato sintático inválido|"
    r"falha de conexão \([^)]+\)[^.\n]*|"
    r"falha temporária/rede[^.\n]*|"
    r"erro SSL/rede[^.\n]*|"
    r"retornou HTTP (?:4\d\d|5\d\d)[^.\n]*)",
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
                    time.sleep(30 * tentativa)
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
    st.caption("💡 Dica: no plano gratuito, aguarde ~30–60s entre uma aba e outra para evitar erro 429.")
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
                st.markdown(aplicar_marcacao_vermelha_markdown(res), unsafe_allow_html=True)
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
                st.markdown(aplicar_marcacao_vermelha_markdown(res), unsafe_allow_html=True)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Revisao_Citacoes"),
                    "gramatica_e_citacoes.docx",
                )

    with tab3:
        st.subheader("Auditoria de Referências (Somente Seção de Referências)")
        if st.button("Auditar Referências"):
            data_hoje = datetime.now().strftime("%d/%m/%Y")
            with st.spinner("Verificando DOIs/URLs e auditando apenas a seção de Referências..."):
                diagnostico_links = auditar_links_referencias(
                    blocos["referencias"], max_itens=25
                )
                prompt = (
                    "Aja como Bibliotecário da UFSC em atuação na Encontros Bibli, sem usar nomes pessoais fictícios ou inventados. "
                    f"DATA DE REFERÊNCIA ATUAL: {data_hoje}. Qualquer data de publicação ou acesso igual ou anterior a {data_hoje} NÃO é data futura.\n\n"
                    "ESCOPO RESTRITO: Analise EXCLUSIVAMENTE o bloco da seção de Referências fornecido abaixo. "
                    "NÃO analise o corpo do artigo, introdução, metodologia ou resultados.\n\n"
                    "PROIBIÇÃO ABSOLUTA DE MODIFICAÇÃO: NÃO reescreva, NÃO corrija, NÃO numere, NÃO reordene e NÃO altere o texto original das referências. "
                    "Sua função é APENAS auditar e apontar conformidades, inconformidades normativas (NBR 6023 e regras da revista) e indícios de inconsistência ou possível invenção/alucinação.\n\n"
                    "REGRA DE DATAS E CRONOLOGIA: Uma obra só pode ser acessada após ou no momento de sua publicação (ou publicação antecipada/ahead of print/online first). "
                    "Apenas sinalize inconsistência cronológica se houver data posterior a " + data_hoje + " ou se a data de acesso for anterior à data de publicação sem explicação plausível.\n\n"
                    "REGRA SOBRE FALHAS DE REDE (ConnectTimeout / ConnectionError / SSLError / bloqueio): "
                    "Servidores institucionais antigos, repositórios ou periódicos acadêmicos frequentemente apresentam timeout, recusa de conexão ou bloqueio a requisições automatizadas. "
                    "Uma falha de conexão isolada NÃO prova que a obra não existe nem que foi inventada por IA. "
                    "Quando o restante da referência (autor, título, veículo/editora, ano e domínio) for coerente e a única limitação for falha de conexão/timeout, NÃO classifique automaticamente como invenção — prefira [Não confirmável sem consulta externa] ou [Consistência aparente] com ressalva de falha de rede/timeout. "
                    "Reserve indício forte de invenção/alucinação para casos com contradição concreta (ex.: DOI inexistente no Crossref com título/ano incompatíveis, URL/domínio artificial ou incongruência evidente na referência).\n\n"
                    "USE O DIAGNÓSTICO AUTOMÁTICO DE REDE/CROSSREF FORNECIDO ABAIXO COMO EVIDÊNCIA OBJETIVA para DOI e URL.\n\n"
                    "Para CADA referência da lista, avalie de forma objetiva:\n"
                    "1. Título da obra / periódico: coerência do título, veículo e comparação com o título retornado pelo Crossref (quando disponível).\n"
                    "2. DOI: validade sintática, correspondência com a obra e resultado da consulta Crossref.\n"
                    "3. URL: coerência do domínio/caminho e resultado do teste HTTP (lembrando que timeout/erro de conexão não comprova inexistência).\n"
                    "4. Local / veículo de publicação: compatibilidade de revista, editora, cidade ou base com a obra.\n"
                    "5. Livro / capítulo de livro: se houver livro ou capítulo, coerência da obra maior, autoria/organização, paginação e publicação.\n"
                    "6. Legislação / leis: se houver lei, decreto ou norma jurídica, consistência da identificação e indícios de inconsistência ou invenção.\n"
                    "7. Status de credibilidade: classifique como [Consistência aparente], [Inconsistência / indício suspeito] ou [Não confirmável sem consulta externa].\n\n"
                    "Ao final, apresente um RESUMO GERAL com a contagem de itens por status e os principais alertas encontrados.\n"
                    f"\n--- DIAGNÓSTICO AUTOMÁTICO DE DOIS E URLS ---\n{diagnostico_links}\n"
                    f"\n--- SEÇÃO DE REFERÊNCIAS ---\n{blocos['referencias']}"
                )
                res = realizar_analise(prompt, api_key)
                st.markdown(aplicar_marcacao_vermelha_markdown(res), unsafe_allow_html=True)
                st.download_button(
                    "📥 Baixar Relatório",
                    gerar_docx(res, "Auditoria_Referencias"),
                    "referencias.docx",
                )
