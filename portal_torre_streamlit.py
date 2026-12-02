import hashlib
import hmac
import json
import io
import requests
import html
import os
import secrets
import sqlite3
import time
from threading import RLock
from contextvars import ContextVar
from urllib.parse import quote, urlparse
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from io import BytesIO

import streamlit as st
import pandas as pd
import altair as alt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from streamlit.components.v1 import html as components_html

DB_PATH = Path(os.getenv("TORRE_DB_PATH", "torre_usuarios.db"))
USUARIOS_JSON = Path(os.getenv("TORRE_USUARIOS_JSON", "usuarios.json"))
ITERACOES = 600_000
FUSO_BRASILIA = ZoneInfo("America/Sao_Paulo")

# Catálogo dos indicadores. Para disponibilizar um indicador, preencha a URL.
# Os títulos foram mantidos alinhados à Central HTML atual.
INDICADORES = {
    "Armazenagem": [
        {"titulo": "Chatbot Torre Logística", "url": "https://chatbot-logistica-e4cpfbcta3qyqchopsdjeg.streamlit.app/", "icone": "🤖", "periodicidade": "Em Construção", "ultima_atualizacao": "-"},
        {"titulo": "Separação e Faturamento", "url": "https://dashboard-slaseparacaofaturamento-mdnfzinkaebwzysne83ewp.streamlit.app/", "icone": "📊", "periodicidade": "Esporádica", "ultima_atualizacao": "30/11/2026"},
        {"titulo": "Pedidos para LPs", "url": "https://pedidoslpsaas-y44bkbmcg4kon8fogbro34.streamlit.app/", "icone": "📦", "periodicidade": "Mensal", "ultima_atualizacao": "Outubro/2026"},
        {"titulo": "Resultado do DRE", "url": "https://resultadodre-lk6rh4ahefeuwfhwrg2ioc.streamlit.app/", "icone": "💰", "periodicidade": "Mensal", "ultima_atualizacao": "Outubro/2026"},
        {"titulo": "Valores dos EAs", "url": "https://valorestoques-eas-73bxfsks3rnoxjo44fuqm7.streamlit.app/", "icone": "📈", "periodicidade": "Mensal", "ultima_atualizacao": "Dezembro/2026"},
        {"titulo": "Atendimento de OVs nos TLs", "url": "https://atendimento-de-ovs-nos-tls-in3rykeacnvjxedhb7r9zc.streamlit.app/", "icone": "📋", "periodicidade": "Esporádica", "ultima_atualizacao": "02/12/2026"},
        {"titulo": "Taxa de Ocupação dos CDs", "url": "https://taxadeocupacaodoscds-tfx8ftu78n46vhvn5dxc7k.streamlit.app/", "icone": "🏭", "periodicidade": "Esporádica", "ultima_atualizacao": "30/11/2026"},
        {"titulo": "Pedidos Canal Vermelho", "url": "https://cuencjwy3ahhnzymzsspuc.streamlit.app/", "icone": "⚡", "periodicidade": "Esporádica", "ultima_atualizacao": "30/11/2026"},
        {"titulo": "Pedidos LPs e AAs NFs não Agrupadas", "url": "https://nfs-nao-agrupadas-juqvjn8nhbzuhzzdfwknbl.streamlit.app/", "icone": "🧾", "periodicidade": "Esporádica", "ultima_atualizacao": "01/10 a 30/11/2026"},
        {"titulo": "Faturas dos OPLs", "url": "https://faturasdosopls-fdgzskwvbciwkgubekfjcz.streamlit.app/", "icone": "💵", "periodicidade": "Mensal", "ultima_atualizacao": "Novembro/2026"},
        {"titulo": "Recebimento de Usados", "url": "https://controlederecebimentodeusados-ucfnrvqwuceiet5q7tt4wn.streamlit.app/", "icone": "♻️", "periodicidade": "Mensal", "ultima_atualizacao": "Novembro/2026"},
        {"titulo": "Nível de Serviços dos OPLs", "url": "https://niveldeservicoopls-sgrryyugyheukmxp2xtzp8.streamlit.app/", "icone": "🚚", "periodicidade": "Esporádica", "ultima_atualizacao": "30/11/2026"},
        {"titulo": "Forecast e Realizado", "url": "https://forecasterealizado-kebvdtavq5yc8s9kwrfqiu.streamlit.app/", "icone": "🔢", "periodicidade": "Mensal", "ultima_atualizacao": "Novembro/2026"},
        {"titulo": "Simulação de Pedidos", "url": "https://simulacaopedidos-myjtjrm3nklxzprutjpbd5.streamlit.app/", "icone": "🧮", "periodicidade": "Mensal", "ultima_atualizacao": "Outubro/2026"},
    ],
    "Triagem": [],
    "Reversa": [],
}

FONTES_REMOTAS = {
    "Separação e Faturamento": {"repositorio": "TorredaLogistica/dashboard-sla_separacao_faturamento", "branch": "main", "arquivo": "Faturamento SLA 2026_processado.parquet", "formato": "parquet"},
    "Pedidos para LPs": {"repositorio": "TorredaLogistica/Pedidos_LPs_AAs", "branch": "main", "arquivo": "Base OTIF SOE AAs e LPs.xlsx", "formato": "xlsx"},
    "Resultado do DRE": {"repositorio": "TorredaLogistica/Resultado_DRE", "branch": "main", "arquivo": "Resultado DRE.xlsx", "formato": "xlsx"},
    "Valores dos EAs": {"repositorio": "TorredaLogistica/Valor_Estoques_-EAs", "branch": "main", "arquivo": "Valor Estoque EAs_Consolidado.parquet", "formato": "parquet"},
    "Atendimento de OVs nos TLs": {"repositorio": "TorredaLogistica/Atendimento-de-OVs-nos-TLs", "branch": "main", "arquivo": "Base OVs TLs.parquet", "formato": "parquet"},
    "Taxa de Ocupação dos CDs": {"repositorio": "TorredaLogistica/Taxa_de_Ocupacao_dos_CDs", "branch": "main", "arquivo": "Ocupação dos CDs.xlsx", "formato": "xlsx"},
    "Pedidos Canal Vermelho": {"repositorio": "TorredaLogistica/Canal_Vermelho", "branch": "main", "arquivo": "Base OTIF.parquet", "formato": "parquet"},
    "Pedidos LPs e AAs NFs não Agrupadas": {"repositorio": "TorredaLogistica/NFs-Nao-Agrupadas", "branch": "main", "arquivo": "Base Tracking.xlsx", "formato": "xlsx"},
    "Faturas dos OPLs": {"repositorio": "TorredaLogistica/Faturas_dos_OPLs", "branch": "main", "arquivo": "Base Fatura.xlsx", "formato": "xlsx"},
    "Recebimento de Usados": {"repositorio": "TorredaLogistica/Controle_de_Recebimento_de_Usados", "branch": "main", "arquivo": "Controle de Recebimento de Materiais.xlsx", "formato": "xlsx"},
    "Nível de Serviços dos OPLs": {"repositorio": "TorredaLogistica/Nivel_De_Servico_OPLs", "branch": "main", "arquivo": "Base Otif 2026.parquet", "formato": "parquet"},
    "Forecast e Realizado": {"repositorio": "TorredaLogistica/Forecast_e_Realizado", "branch": "main", "arquivo": "Farol.xlsx", "formato": "xlsx"},
    "Simulação de Pedidos": {"repositorio": "TorredaLogistica/Simulacao_Pedidos", "branch": "main", "arquivo": "Base_Pedidos_AAs_PLs_2026.parquet", "formato": "parquet"},
}

st.set_page_config(page_title="Claro | Central de Inteligência Operacional", page_icon="🔴", layout="wide")


def agora_iso():
    # Armazena o instante em UTC para manter ordenação e auditoria consistentes.
    return datetime.now(timezone.utc).isoformat()


def data_hora_brasilia(valor):
    if not valor:
        return "-"
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M:%S")
    except (TypeError, ValueError):
        return str(valor)


def normalizar_usuario(valor: str) -> str:
    import unicodedata
    valor = unicodedata.normalize("NFD", str(valor or "").strip())
    valor = "".join(c for c in valor if unicodedata.category(c) != "Mn")
    return "".join(c for c in valor.upper() if ("A" <= c <= "Z") or ("0" <= c <= "9"))


def normalizar_email(valor: str) -> str:
    return (valor or "").strip().lower()


def sha256(valor: str) -> str:
    return hashlib.sha256(valor.encode("utf-8")).hexdigest()


def gerar_hash_senha(senha: str, salt_hex: str | None = None):
    salt_hex = salt_hex or secrets.token_hex(16)
    derivado = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(salt_hex), ITERACOES, dklen=32)
    return derivado.hex(), salt_hex


def conferir_senha(senha: str, salt_hex: str, hash_esperado: str, iteracoes: int):
    derivado = hashlib.pbkdf2_hmac("sha256", senha.encode(), bytes.fromhex(salt_hex), int(iteracoes), dklen=32).hex()
    return hmac.compare_digest(derivado, hash_esperado)


def conectar():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def gerar_url_canal_vermelho():
    ts = str(int(datetime.now(timezone.utc).timestamp()))
    nonce = secrets.token_hex(16)
    mensagem = f"{CANAL_VERMELHO_APP_ID}|{ts}|{nonce}"
    assinatura = hmac.new(
        CANAL_VERMELHO_SHARED_KEY.encode("utf-8"),
        mensagem.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return (
        f"{CANAL_VERMELHO_URL}?portal_ts={quote(ts)}"
        f"&portal_nonce={quote(nonce)}&portal_sig={quote(assinatura)}"
    )


def registrar_acesso_indicador(usuario_atual, area, indicador, url):
    if "sessao_acesso_id" not in st.session_state:
        st.session_state.sessao_acesso_id = secrets.token_hex(16)
    with conectar() as con:
        con.execute(
            """INSERT INTO acessos_indicadores
               (usuario_id,nome_completo,usuario,area,indicador,url,acessado_em,sessao_id)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                usuario_atual.get("id"),
                usuario_atual.get("nome_completo"),
                usuario_atual.get("usuario"),
                area,
                indicador,
                url,
                agora_iso(),
                st.session_state.sessao_acesso_id,
            ),
        )


def excluir_acessos_indicadores(ids_acessos, administrador, motivo="EXCLUSAO_SELECIONADA"):
    ids_validos = sorted({int(acesso_id) for acesso_id in ids_acessos if acesso_id is not None})
    if not ids_validos:
        return 0
    placeholders = ",".join("?" for _ in ids_validos)
    with conectar() as con:
        registros = con.execute(
            f"SELECT * FROM acessos_indicadores WHERE id IN ({placeholders})",
            ids_validos,
        ).fetchall()
        if not registros:
            return 0
        referencia = json.dumps(
            {
                "motivo": motivo,
                "quantidade": len(registros),
                "ids": [registro["id"] for registro in registros],
            },
            ensure_ascii=False,
        )
        con.execute(f"DELETE FROM acessos_indicadores WHERE id IN ({placeholders})", ids_validos)
        con.execute(
            "INSERT INTO auditoria(acao,referencia,administrador,criado_em) VALUES(?,?,?,?)",
            ("EXCLUIR_ACESSOS_INDICADORES", referencia, administrador, agora_iso()),
        )
    return len(registros)


def consultar_acessos_indicadores(data_inicial, data_final, area=None, indicador=None, usuario_id=None):
    inicio_local = datetime.combine(data_inicial, datetime.min.time(), tzinfo=FUSO_BRASILIA)
    fim_local = datetime.combine(data_final, datetime.max.time(), tzinfo=FUSO_BRASILIA)
    inicio_utc = inicio_local.astimezone(timezone.utc).isoformat()
    fim_utc = fim_local.astimezone(timezone.utc).isoformat()
    filtros = ["acessado_em BETWEEN ? AND ?"]
    parametros = [inicio_utc, fim_utc]
    if area and area != "Todas":
        filtros.append("area=?")
        parametros.append(area)
    if indicador and indicador != "Todos":
        filtros.append("indicador=?")
        parametros.append(indicador)
    if usuario_id:
        filtros.append("usuario_id=?")
        parametros.append(usuario_id)
    with conectar() as con:
        linhas = con.execute(
            f"""SELECT id,usuario_id,nome_completo,usuario,area,indicador,url,acessado_em,sessao_id
                FROM acessos_indicadores
                WHERE {' AND '.join(filtros)}
                ORDER BY acessado_em DESC""",
            parametros,
        ).fetchall()
    return [dict(linha) for linha in linhas]


def exibir_relatorio_acessos(usuarios_admin):
    st.subheader("Acessos aos indicadores")
    st.caption(
        "O relatório registra somente a abertura do indicador pela Central. Não registra filtros, conteúdo consultado "
        "ou ações realizadas dentro do indicador. Utilize os dados para análise de adoção e suporte, não para avaliação individual de desempenho."
    )
    hoje = datetime.now(FUSO_BRASILIA).date()
    primeiro_dia = hoje.replace(day=1)
    f1, f2, f3 = st.columns(3)
    data_inicial = f1.date_input("Data inicial", value=primeiro_dia, key="acesso_data_inicial")
    data_final = f2.date_input("Data final", value=hoje, key="acesso_data_final")
    area = f3.selectbox("Área", ["Todas"] + list(INDICADORES.keys()), key="acesso_area")

    nomes_indicadores = sorted({item["titulo"] for itens in INDICADORES.values() for item in itens})
    usuarios_opcoes = {"Todos": None}
    for item in usuarios_admin:
        rotulo = item.get("nome_completo") or item.get("usuario") or f"Cadastro {item['id']}"
        usuarios_opcoes[f"{rotulo} | {item.get('usuario') or 'legado'}"] = item["id"]
    f4, f5 = st.columns(2)
    indicador = f4.selectbox("Indicador", ["Todos"] + nomes_indicadores, key="acesso_indicador")
    usuario_rotulo = f5.selectbox("Usuário", list(usuarios_opcoes.keys()), key="acesso_usuario")

    if data_inicial > data_final:
        st.error("A data inicial não pode ser posterior à data final.")
        return

    acessos = consultar_acessos_indicadores(
        data_inicial, data_final, area, indicador, usuarios_opcoes[usuario_rotulo]
    )
    total = len(acessos)
    usuarios_distintos = len({x["usuario_id"] for x in acessos if x["usuario_id"] is not None})
    indicadores_distintos = len({x["indicador"] for x in acessos})
    ultimo = data_hora_brasilia(acessos[0]["acessado_em"]) if acessos else "-"
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total de acessos", total)
    k2.metric("Usuários distintos", usuarios_distintos)
    k3.metric("Indicadores acessados", indicadores_distintos)
    k4.metric("Último acesso", ultimo)

    if not acessos:
        st.info("Nenhum acesso foi registrado para os filtros selecionados.")
    else:
        df = pd.DataFrame(acessos)
        df["Data e hora"] = df["acessado_em"].apply(data_hora_brasilia)
        df["Nome"] = df["nome_completo"].fillna("Cadastro legado")
        df["Usuário"] = df["usuario"].fillna("Não disponível")
        st.markdown("#### Detalhamento dos acessos")
        tabela_exclusao = df[["id", "Data e hora", "Nome", "Usuário", "area", "indicador"]].rename(
            columns={"area": "Área", "indicador": "Indicador"}
        )
        tabela_exclusao.insert(0, "Excluir", False)
        tabela_editada = st.data_editor(
            tabela_exclusao,
            use_container_width=True,
            hide_index=True,
            disabled=["id", "Data e hora", "Nome", "Usuário", "Área", "Indicador"],
            column_config={
                "Excluir": st.column_config.CheckboxColumn(
                    "Selecionar", help="Marque os registros que devem ser excluídos."
                ),
                "id": None,
            },
            key="grade_exclusao_acessos",
        )
        ids_selecionados = tabela_editada.loc[tabela_editada["Excluir"], "id"].astype(int).tolist()

        por_indicador = (
            df.groupby(["area", "indicador"], dropna=False)
              .agg(Acessos=("id", "count"), Usuarios_distintos=("usuario_id", "nunique"), Ultimo_acesso=("acessado_em", "max"))
              .reset_index()
        )
        por_indicador["Último acesso"] = por_indicador["Ultimo_acesso"].apply(data_hora_brasilia)
        st.markdown("#### Resumo por indicador")
        st.dataframe(
            por_indicador[["area", "indicador", "Acessos", "Usuarios_distintos", "Último acesso"]].rename(
                columns={"area": "Área", "indicador": "Indicador", "Usuarios_distintos": "Usuários distintos"}
            ),
            use_container_width=True,
            hide_index=True,
        )

    if acessos:
        st.markdown("#### Exclusão de registros")
        st.caption(
            "Marque os registros desejados na coluna Selecionar ou utilize a exclusão de todos os acessos "
            "retornados pelos filtros atuais. As exclusões ficam registradas na auditoria administrativa."
        )
        excluir_col1, excluir_col2 = st.columns(2)
        with excluir_col1:
            confirmar_selecionados = st.checkbox(
                f"Confirmo a exclusão dos registros selecionados ({len(ids_selecionados)}).",
                key="confirmar_exclusao_acessos_selecionados",
            )
            if st.button(
                "Excluir registros selecionados",
                use_container_width=True,
                disabled=not ids_selecionados or not confirmar_selecionados,
                key="excluir_acessos_selecionados",
            ):
                quantidade = excluir_acessos_indicadores(
                    ids_selecionados,
                    st.session_state.admin_logado,
                    motivo="EXCLUSAO_SELECIONADA",
                )
                st.success(f"{quantidade} registro(s) de acesso excluído(s).")
                st.rerun()
        with excluir_col2:
            ids_filtrados = [int(item["id"]) for item in acessos]
            confirmar_periodo = st.checkbox(
                f"Confirmo a exclusão de todos os acessos filtrados ({len(ids_filtrados)}).",
                key="confirmar_exclusao_todos_acessos_filtrados",
            )
            if st.button(
                "Excluir todos os acessos filtrados",
                use_container_width=True,
                disabled=not confirmar_periodo,
                key="excluir_todos_acessos_filtrados",
            ):
                quantidade = excluir_acessos_indicadores(
                    ids_filtrados,
                    st.session_state.admin_logado,
                    motivo="EXCLUSAO_TOTAL_FILTROS",
                )
                st.success(f"{quantidade} registro(s) de acesso excluído(s).")
                st.rerun()

    ids_com_acesso = {x["usuario_id"] for x in acessos if x["usuario_id"] is not None}
    sem_acesso = [
        {
            "Nome": u.get("nome_completo") or "Cadastro legado",
            "Usuário": u.get("usuario") or "Não disponível",
            "Status": "Ativo" if u.get("ativo") else "Desativado",
        }
        for u in usuarios_admin if u.get("ativo") and u["id"] not in ids_com_acesso
    ]
    with st.expander(f"Usuários ativos sem clique registrado no período ({len(sem_acesso)})"):
        st.caption("A ausência de registro significa apenas que não houve abertura pela Central no período selecionado.")
        if sem_acesso:
            st.dataframe(pd.DataFrame(sem_acesso), use_container_width=True, hide_index=True)
        else:
            st.success("Todos os usuários ativos possuem ao menos um clique registrado no período.")

    if acessos:
        csv = pd.DataFrame(acessos).to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Exportar acessos filtrados (CSV)",
            csv,
            f"acessos_indicadores_{data_inicial}_{data_final}.csv",
            "text/csv",
            use_container_width=True,
        )


def _github_token():
    try:
        return str(st.secrets.get("GITHUB_TOKEN", "")).strip()
    except Exception:
        return ""


def _github_headers():
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class _GitHubLimite(RuntimeError):
    def __init__(self, ate):
        self.ate = ate
        horario = datetime.fromtimestamp(ate, timezone.utc).astimezone(ZoneInfo("America/Sao_Paulo"))
        super().__init__(f"Limite do GitHub: novas consultas a partir de {horario:%d/%m %H:%M:%S} (Brasília).")


_GITHUB_STATUS_CACHE = "Em cache: limite temporário do GitHub"


@st.cache_resource(max_entries=4, show_spinner=False)
def _github_estado(chave):
    return {"lock": RLock(), "pausa": 0.0, "falhas": 0, "fontes": {}}


def _github_estado_atual(headers):
    autenticacao = headers.get("Authorization", "")
    return _github_estado(hashlib.sha256(autenticacao.encode()).hexdigest())


def _github_numero(valor):
    try:
        numero = float(valor)
        return numero if 0 <= numero < float("inf") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _github_api_get(url, headers, timeout):
    estado = _github_estado_atual(headers)
    with estado["lock"]:
        agora = time.time()
        if agora < estado["pausa"]:
            raise _GitHubLimite(estado["pausa"])
        resposta = requests.get(url, headers=headers, timeout=timeout)
        agora = time.time()
        cab = resposta.headers
        restante_zero = cab.get("X-RateLimit-Remaining") == "0"
        reset = _github_numero(cab.get("X-RateLimit-Reset")) if restante_zero else 0.0
        retry = _github_numero(cab.get("Retry-After"))
        status = resposta.status_code
        bloqueio = status == 429 or (status == 403 and (
            restante_zero or retry > 0 or "rate limit" in resposta.text[:4096].casefold()
            or "abuse detection" in resposta.text[:4096].casefold()))
        if bloqueio:
            estado["falhas"] += 1
            espera = min(900, 60 * 2 ** min(estado["falhas"] - 1, 4))
            menor_pausa = 1 if reset > agora or retry else espera
            estado["pausa"] = max(agora + menor_pausa, agora + retry + bool(retry), reset + bool(reset))
            raise _GitHubLimite(estado["pausa"])
        if status in (200, 304):
            estado["falhas"] = 0
            if reset > agora:
                estado["pausa"] = reset + 1
        return resposta


def _limpar_metadados_fontes():
    # Solicita nova verificacao sem apagar ETags, ultima versao conhecida ou pausa.
    estado = _github_estado_atual(_github_headers())
    with estado["lock"]:
        for item in estado["fontes"].values():
            item["expira"] = min(item["expira"], item["consultado"] + 60)


_CIO_AVISO_GITHUB = ContextVar("cio_aviso_github", default=None)


def _cio_registrar_limite_github(nome, ate, sem_dados=False):
    aviso = _CIO_AVISO_GITHUB.get()
    if aviso is not None:
        aviso["ate"] = max(aviso["ate"], ate)
        if nome and sem_dados:
            aviso["sem_dados"].add(nome)


def obter_metadados_fonte(nome, repositorio, branch, arquivo, token_marcador=""):
    headers = _github_headers()
    estado = _github_estado_atual(headers)
    chave = (nome, repositorio, branch, arquivo)
    intervalo = 120 if "Authorization" in headers else 1200
    with estado["lock"]:
        item = estado["fontes"].get(chave)
        if item and time.time() < item["expira"]:
            return dict(item["meta"])
        try:
            meta, etag = _consultar_metadados_fonte(nome, repositorio, branch, arquivo, headers, item)
        except _GitHubLimite as exc:
            _cio_registrar_limite_github(nome, exc.ate, sem_dados=item is None)
            if item is None:
                raise
            return {**item["meta"], "Status": _GITHUB_STATUS_CACHE, "Pausa": str(exc), "PausaAte": exc.ate}
        agora = time.time()
        estado["fontes"][chave] = {"meta": meta, "etag": etag, "expira": agora + intervalo,
                                   "consultado": agora}
        return dict(meta)


def _consultar_metadados_fonte(nome, repositorio, branch, arquivo, headers, item):
    caminho_real = item["meta"]["Arquivo"] if item else arquivo
    caminhos = [caminho_real]
    if nome == "Pedidos Canal Vermelho" and not arquivo.startswith("data/"):
        caminhos.extend(c for c in (arquivo, f"data/{arquivo}") if c != caminho_real)
    for caminho_real in caminhos:
        url = _github_url_conteudo(repositorio, branch, caminho_real)
        cab = dict(headers)
        if item and item["etag"] and caminho_real == item["meta"]["Arquivo"]:
            cab["If-None-Match"] = item["etag"]
        resposta = _github_api_get(url, cab, timeout=(5, 15))
        if resposta.status_code == 304 and item:
            return item["meta"], resposta.headers.get("ETag") or item["etag"]
        if resposta.status_code == 404:
            continue
        resposta.raise_for_status()
        dados = resposta.json()
        meta = {"Indicador": nome, "Repositório": repositorio, "Arquivo": caminho_real,
                "Formato": Path(caminho_real).suffix.lower().lstrip("."),
                "Tamanho (MB)": round(float(dados.get("size", 0)) / 1024 / 1024, 2),
                "Download": dados.get("download_url"), "SHA": dados.get("sha"),
                "Status": "Disponível"}
        _sha_fonte(meta)
        return meta, resposta.headers.get("ETag")
    raise FileNotFoundError(f"Arquivo não localizado ou sem permissão em {repositorio}: {arquivo}")


def _github_url_conteudo(repositorio, branch, arquivo):
    return f"https://api.github.com/repos/{repositorio}/contents/{quote(arquivo, safe='/')}?ref={quote(branch, safe='')}"


def _baixar_fonte_github(meta, repositorio, branch, timeout):
    # Se a verificacao falhou, o cache por SHA pode servir a base carregada.
    # Em cache miss, nao baixa uma versao desconhecida sob um SHA antigo.
    if meta.get("Pausa"):
        _cio_registrar_limite_github(meta.get("Indicador"), meta["PausaAte"], sem_dados=True)
        raise RuntimeError(meta["Pausa"])
    url = meta.get("Download")
    resposta = requests.get(url, timeout=timeout) if url else None
    if resposta is None or (resposta.status_code in (401, 403, 404) and _github_token()):
        headers = {**_github_headers(), "Accept": "application/vnd.github.raw+json"}
        try:
            resposta = _github_api_get(_github_url_conteudo(repositorio, branch, meta["Arquivo"]), headers, timeout)
        except _GitHubLimite as exc:
            _cio_registrar_limite_github(meta.get("Indicador"), exc.ate, sem_dados=True)
            raise
    resposta.raise_for_status()
    return resposta.content


def _sha_fonte(meta):
    sha = meta.get("SHA")
    if not sha:
        raise ValueError("Não foi possível identificar a versão da base.")
    return sha


def carregar_base_github(nome, repositorio, branch, arquivo, formato, token_marcador="", guia=0):
    meta = obter_metadados_fonte(nome, repositorio, branch, arquivo, token_marcador)
    return _carregar_base_github_versao(nome, repositorio, branch, arquivo, formato,
                                       token_marcador, guia, _sha_fonte(meta), meta)


@st.cache_data(max_entries=20, show_spinner=False)
def _carregar_base_github_versao(nome, repositorio, branch, arquivo, formato, token_marcador, guia, sha, _meta):
    conteudo = io.BytesIO(_baixar_fonte_github(_meta, repositorio, branch, (5, 180)))
    formato = str(formato).lower()
    if formato == "parquet":
        return pd.read_parquet(conteudo)
    if formato == "xlsx":
        return pd.read_excel(conteudo, sheet_name=guia, engine="openpyxl")
    if formato == "xlsb":
        return pd.read_excel(conteudo, engine="calamine")
    raise ValueError(f"Formato remoto não suportado: {formato}")


class DadosEAsIndisponiveis(ValueError):
    """Condição conhecida que pode ser exibida no card sem expor detalhes técnicos."""


def _chave_eas(valor):
    import unicodedata
    texto = unicodedata.normalize("NFKD", str(valor).strip().casefold())
    return " ".join("".join(c if c.isalnum() else " " for c in texto if not unicodedata.combining(c)).split())


def _coluna_eas(df, *nomes):
    colunas = {_chave_eas(c): c for c in df.columns}
    return next((colunas[_chave_eas(n)] for n in nomes if _chave_eas(n) in colunas), None)


def _competencia_eas(serie):
    meses = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
    datas = pd.to_datetime(serie.astype(str).str.strip(), errors="coerce", dayfirst=True, format="mixed")
    texto = serie.map(_chave_eas)
    partes = texto.str.extract(r"^(\w+) (\d{4})$")
    mapa = {_chave_eas(n): i for i, n in enumerate(meses, 1)}
    mapa.update({_chave_eas(n[:3]): i for i, n in enumerate(meses, 1)})
    mes = partes[0].map(mapa).fillna(pd.to_numeric(partes[0], errors="coerce"))
    complemento = pd.to_datetime(dict(year=pd.to_numeric(partes[1], errors="coerce"), month=mes, day=1), errors="coerce")
    return datas.fillna(complemento).dt.to_period("M")


def _preparar_eas(df):
    valor = _coluna_eas(df, "Val.utiliz.livre", "VALOR")
    if valor is None:
        raise DadosEAsIndisponiveis("Coluna de valor não localizada")
    datas = pd.Series(pd.NaT, index=df.index, dtype="period[M]")
    for nomes in (("DATA REFERÊNCIA", "DATA", "DT REFERÊNCIA", "DATA ESTOQUE", "DATA BASE", "COMPETÊNCIA"),
                  ("MÊS/ANO", "MÊS ANO", "PERÍODO", "MES_ANO")):
        coluna = _coluna_eas(df, *nomes)
        if coluna is not None:
            datas = datas.fillna(_competencia_eas(df[coluna]))
    mes, ano = _coluna_eas(df, "MÊS"), _coluna_eas(df, "ANO")
    if mes is not None and ano is not None:
        datas = datas.fillna(_competencia_eas(df[mes].astype(str) + " " + df[ano].astype(str).str.replace(r"\.0$", "", regex=True)))
    if not datas.notna().any():
        raise DadosEAsIndisponiveis("Competência não identificada na base")
    base = pd.DataFrame({"mes": datas, "valor": pd.to_numeric(df[valor], errors="coerce")})
    for destino, aliases in (("cd", ("CD Origem",)), ("empresa", ("Empresa",))):
        coluna = _coluna_eas(df, *aliases)
        if coluna is not None:
            base[destino] = df[coluna].map(_chave_eas)
    dimensoes = [c for c in ("mes", "cd", "empresa") if c in base]
    return base.groupby(dimensoes, sort=False, as_index=False)["valor"].sum(min_count=1)


def _carregar_resumo_eas(repositorio, branch, arquivo, formato, guia, token_marcador):
    meta = obter_metadados_fonte("Valores dos EAs", repositorio, branch, arquivo, token_marcador)
    return _carregar_resumo_eas_versao(repositorio, branch, arquivo, formato, guia,
                                       token_marcador, _sha_fonte(meta), meta)


@st.cache_data(max_entries=4, show_spinner=False)
def _carregar_resumo_eas_versao(repositorio, branch, arquivo, formato, guia, token_marcador, sha, _meta):
    if formato == "xlsx":
        df = pd.read_excel(io.BytesIO(_baixar_fonte_github(_meta, repositorio, branch, (5, 25))),
                           sheet_name=guia, engine="openpyxl")
    else:
        df = _carregar_base_github_versao("Valores dos EAs", repositorio, branch, arquivo,
                                        formato, token_marcador, guia, sha, _meta)
    return _preparar_eas(df)


def _calcular_eas(base, cd, empresa):
    # Usa a mesma competência global para não trocar o mês ao trocar o filtro.
    atual = base["mes"].max()
    recorte = base
    for coluna, selecao, rotulo in (("cd", cd, "CD Origem"), ("empresa", empresa, "Empresa")):
        if selecao != "Consolidado":
            if coluna not in base:
                raise DadosEAsIndisponiveis(f"Filtro {rotulo} não disponível na base")
            recorte = recorte[recorte[coluna] == _chave_eas(selecao)]
    valores = recorte.groupby("mes")["valor"].sum(min_count=1)
    saldo = valores.get(atual)
    anterior = valores.get(atual - 1)
    if pd.isna(saldo):
        raise DadosEAsIndisponiveis(f"Sem dados no recorte em {atual.month:02d}/{atual.year}")
    delta = None if pd.isna(anterior) or anterior == 0 else (saldo - anterior) / abs(anterior) * 100
    return saldo, atual, delta


def _card_valores_eas(cd, empresa):
    fonte = FONTES_REMOTAS["Valores dos EAs"]
    try:
        base = _carregar_resumo_eas(fonte["repositorio"], fonte["branch"], fonte["arquivo"],
                                   fonte["formato"], fonte.get("guia", 0),
                                   "configurado" if _github_token() else "publico")
        saldo, mes, delta = _calcular_eas(base, cd, empresa)
    except DadosEAsIndisponiveis as exc:
        return "—", html.escape(str(exc)), "Sem comparativo mensal", "#c9bdc0"
    except Exception:
        return "—", "Fonte temporariamente indisponível", "Consulte Fontes de dados", "#c9bdc0"
    valor = f"R$ {saldo / 1_000_000:,.2f} MM".replace(",", "_").replace(".", ",").replace("_", ".")
    detalhe = f"Dados da base • {mes.month:02d}/{mes.year}"
    if delta is None:
        return valor, detalhe, "Sem comparativo mensal", "#c9bdc0"
    seta = "▲ " if delta > 0 else "▼ " if delta < 0 else ""
    comparativo = f"{seta}{delta:+.1f}% vs mês anterior".replace(".", ",")
    return valor, detalhe, comparativo, "#20c66b" if delta > 0 else "#ff757d" if delta < 0 else "#c9bdc0"


def _calcular_resumo_faturas(df, cd, empresa, competencia=None):
    # Mesmas agregações da visão executiva de App_Faturas.py.
    obrigatorias = {"MÊS/ANO", "Custo", "Unidade", "Empresa"}
    if not obrigatorias.issubset(df.columns):
        raise ValueError("Colunas da guia Fatura não localizadas")
    datas = pd.to_datetime(df["MÊS/ANO"], errors="coerce")
    referencia = datas.max()
    if pd.isna(referencia):
        raise ValueError("Competência da fatura não identificada")
    mascara = datas.notna()
    if cd != "Consolidado":
        mascara &= df["Unidade"].map(_chave_eas).eq(_chave_eas(cd))
    if empresa != "Consolidado":
        mascara &= df["Empresa"].map(_chave_eas).eq(_chave_eas(empresa))
    if competencia is not None:
        referencia = competencia.to_timestamp()
    atual = df.loc[mascara & (datas.dt.to_period("M").eq(competencia) if competencia is not None else datas.eq(referencia))]
    resumo = {"referencia": referencia}
    if atual.empty:
        return resumo
    custos = pd.to_numeric(atual["Custo"], errors="coerce").fillna(0)
    anterior = pd.to_numeric(df.loc[mascara & datas.eq(referencia - pd.DateOffset(months=1)), "Custo"], errors="coerce").fillna(0).sum()
    total = float(custos.sum())
    resumo.update(total=total, variacao=(total / anterior - 1) * 100 if anterior else None)
    if "Tipo_Local" in atual:
        local = atual["Tipo_Local"].astype(str).str.strip().str.upper()
        for tipo in ("CD", "EA"):
            resumo[tipo.lower()] = float(custos[local.eq(tipo)].sum())
    if "Volume" in atual:
        volumes = pd.to_numeric(atual["Volume"], errors="coerce").fillna(0)
        resumo["volume"] = float(volumes.sum())
        if "Tipo_Despesa" in atual:
            despesa = atual["Tipo_Despesa"].astype(str).str.strip().str.upper()
            for fluxo in ("IN", "OUT"):
                recorte = despesa.eq(f"VOL {fluxo}")
                volume = volumes[recorte].sum()
                resumo[fluxo.lower()] = float(custos[recorte].sum() / volume) if volume else None
    if "Operador_logístico" in atual:
        operadores = atual["Operador_logístico"].astype(str).str.strip().str.upper()
        for opl in ("CELISTICS", "POSTALGOW", "TPC"):
            resumo[opl.lower()] = float(custos[operadores.eq(opl)].sum())
    return resumo


def _ler_resumo_faturas(cd, empresa):
    nome = "Faturas dos OPLs"
    fonte = FONTES_REMOTAS[nome]
    df = carregar_base_github(nome, fonte["repositorio"], fonte["branch"], fonte["arquivo"],
                              fonte["formato"], "configurado" if _github_token() else "publico", guia="Fatura")
    return _calcular_resumo_faturas(df, cd, empresa)


def _br_fatura(valor, casas=2):
    return f"{valor:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def _card_fatura_total(resumo, erro):
    neutro = "#c9bdc0"
    if erro:
        return "—", erro, "Consulte Fontes de dados", neutro
    referencia = resumo["referencia"].strftime("%m/%Y")
    total, variacao = resumo.get("total"), resumo.get("variacao")
    if total is None:
        return "—", f"Sem faturas no recorte • {referencia}", "Sem comparativo mensal", neutro
    valor = f"R$ {_br_fatura(total / 1_000_000)} MM"
    detalhe = f"Fatura total • {referencia}"
    if variacao is None:
        return valor, detalhe, "Sem comparativo mensal", neutro
    seta = "▲ " if variacao > 0 else "▼ " if variacao < 0 else ""
    texto = f"{seta}{variacao:+.1f}% vs mês anterior".replace(".", ",")
    return valor, detalhe, texto, "#ff757d" if variacao > 0 else "#20c66b" if variacao < 0 else neutro


def _itens_cards_faturas(resumo):
    def moeda(chave):
        valor = resumo.get(chave)
        return "—" if valor is None else f"R$ {_br_fatura(valor)}"

    volume, variacao = resumo.get("volume"), resumo.get("variacao")
    return [
        ("CUSTO CD + EA", moeda("total"), "Fatura total", "#e30613"),
        ("CUSTO CD", moeda("cd"), "Centros de distribuição", "#2188ff"),
        ("CUSTO EA", moeda("ea"), "Estações avançadas", "#172b85"),
        ("VOLUME TOTAL", "—" if volume is None else _br_fatura(volume, 0), "Itens/movimentos", "#ff9d76"),
        ("UNITÁRIO IN | OUT", f"{moeda('in')} | {moeda('out')}", "Custo ÷ volume por fluxo", "#6a5acd"),
        ("VARIAÇÃO MENSAL", "—" if variacao is None else f"{variacao:+.1f}%".replace(".", ","),
         "Mesmo recorte vs mês anterior" if variacao is not None else "Sem comparativo mensal", "#22a699"),
        *((f"CUSTO {opl}", moeda(opl.lower()), f"{opl} (Fatura)", "#111827")
          for opl in ("CELISTICS", "POSTALGOW", "TPC")),
    ]


def _exibir_cards_faturas(resumo, contexto, erro):
    referencia = resumo.get("referencia")
    detalhe = f"{referencia.strftime('%m/%Y')} • {contexto}" if referencia is not None else contexto
    cabecalho = (
        '<div class="sla-summary-head"><span>💵 FATURAS DOS OPLs</span>'
        f'<small>{html.escape(detalhe)}</small></div>'
    )
    if erro or "total" not in resumo:
        st.markdown(f'<div class="sla-summary cio-fatura-summary">{cabecalho}</div>', unsafe_allow_html=True)
        st.info(erro or "Sem faturas na competência de referência para os filtros selecionados.")
        return
    cards = "".join(
        f'<div class="sla-mini" style="--fatura-acento:{cor}">'
        f'<span>{html.escape(titulo)}</span><strong>{html.escape(valor)}</strong>'
        f'<small>{html.escape(subtitulo)}</small></div>'
        for titulo, valor, subtitulo, cor in _itens_cards_faturas(resumo)
    )
    st.markdown(
        f'<div class="sla-summary cio-fatura-summary">{cabecalho}'
        f'<div class="sla-summary-grid">{cards}</div></div>',
        unsafe_allow_html=True,
    )


METAS_SF = {
    'claro movel': {'01/2025': 97.94, '02/2025': 98.17, '03/2025': 98.22, '04/2025': 97.46, '05/2025': 98.39, '06/2025': 98.21, '07/2025': 99.05, '08/2025': 98.75, '09/2025': 98.73, '10/2025': 99.46, '11/2025': 96.98, '12/2025': 98.28, '01/2026': 99.5, '02/2026': 99.5, '03/2026': 99.5, '04/2026': 99.5, '05/2026': 99.5, '06/2026': 99.5, '07/2026': 99.5, '08/2026': 99.5, '09/2026': 99.5, '10/2026': 99.5, '11/2026': 99.5, '12/2026': 99.5},
    'claro tv': {'01/2025': 26.91, '02/2025': 31.21, '03/2025': 58.02, '04/2025': 38.19, '05/2025': 54.97, '06/2025': 78.13, '07/2025': 82.01, '08/2025': 73.1, '09/2025': 66.67, '10/2025': 64.25, '11/2025': 63.69, '12/2025': 48.48, '01/2026': 85.02, '02/2026': 85.11, '03/2026': 85.19, '04/2026': 85.04, '05/2026': 84.8, '06/2026': 84.9, '07/2026': 85.19, '08/2026': 84.77, '09/2026': 84.97, '10/2026': 84.97, '11/2026': 85.05, '12/2026': 84.97},
    'embratel': {'01/2025': 43.25, '02/2025': 40.31, '03/2025': 51.7, '04/2025': 27.42, '05/2025': 65.94, '06/2025': 73.6, '07/2025': 55.06, '08/2025': 69.74, '09/2025': 82.46, '10/2025': 64.27, '11/2025': 41.33, '12/2025': 67.61, '01/2026': 80.0, '02/2026': 80.0, '03/2026': 80.01, '04/2026': 80.02, '05/2026': 80.01, '06/2026': 79.99, '07/2026': 79.99, '08/2026': 82.0, '09/2026': 81.98, '10/2026': 82.01, '11/2026': 82.0, '12/2026': 82.0},
    'net': {'01/2025': 54.98, '02/2025': 47.34, '03/2025': 55.8, '04/2025': 36.5, '05/2025': 57.16, '06/2025': 73.98, '07/2025': 67.22, '08/2025': 76.42, '09/2025': 85.52, '10/2025': 75.33, '11/2025': 65.79, '12/2025': 70.59, '01/2026': 90.0, '02/2026': 90.0, '03/2026': 90.0, '04/2026': 90.0, '05/2026': 90.0, '06/2026': 90.0, '07/2026': 90.0, '08/2026': 92.0, '09/2026': 92.0, '10/2026': 92.0, '11/2026': 92.0, '12/2026': 92.0},
    'consolidado': {'01/2025': 76.09, '02/2025': 74.38, '03/2025': 79.52, '04/2025': 72.28, '05/2025': 81.73, '06/2025': 88.07, '07/2025': 82.91, '08/2025': 89.19, '09/2025': 92.77, '10/2025': 88.68, '11/2025': 82.47, '12/2025': 85.94, '01/2026': 94.45, '02/2026': 94.65, '03/2026': 94.63, '04/2026': 94.93, '05/2026': 94.31, '06/2026': 94.21, '07/2026': 94.36, '08/2026': 95.8, '09/2026': 95.36, '10/2026': 95.47, '11/2026': 95.56, '12/2026': 95.47},
}


def _meta_sf(mes, empresa):
    # Mesma meta mensal do dashboard, inclusive o padrão para Claro Fixo.
    return METAS_SF.get(_chave_eas(empresa), METAS_SF['consolidado']).get(mes.strftime('%m/%Y'), 85.0)


def _preparar_sf(df):
    df = df.rename(columns=lambda c: str(c).strip())
    pedido = 'Pedido' if 'Pedido' in df.columns else 'Pedidos'
    if not {'Data NF', 'CD Origem', 'Empresa', pedido}.issubset(df.columns):
        raise ValueError('Colunas obrigatórias de Separação e Faturamento não encontradas')
    data = df['Data NF']
    if pd.api.types.is_numeric_dtype(data):
        data = pd.to_datetime(data, unit='D', origin='1899-12-30', errors='coerce')
    else:
        data = pd.to_datetime(data, errors='coerce', dayfirst=True, format='mixed')
    validas = data.notna()
    if not validas.any():
        raise ValueError('Sem Data NF válida')
    dia = data[validas].dt.normalize()
    mes = dia.max().to_period('M')
    ultimos = dia.index[dia.dt.to_period('M').isin(pd.period_range(end=mes, periods=3, freq='M'))]
    df = df.loc[ultimos]
    dia = dia.loc[ultimos]
    grupos = pd.DataFrame({'dia': dia})
    for destino, origem in [('cd', 'CD Origem'), ('empresa', 'Empresa')]:
        valores = df[origem].fillna('').astype(str)
        mapa = {v: _chave_eas(v) for v in valores.unique()}
        grupos[destino] = valores.map(mapa).replace({'nao informado': '', 'undefined': '', 'nan': '', 'none': '', 'na': ''})
    flags = [f'flag_d{i}' for i in range(3)]
    if set(flags).issubset(df.columns):
        for i, flag in enumerate(flags):
            grupos[f'd{i}'] = df[flag].astype('string').str.strip().str.lower().isin(['1', '1.0', 'true'])
    else:
        if 'aging_num' in df:
            aging = pd.to_numeric(df['aging_num'], errors='coerce')
        else:
            aging = pd.to_numeric(df['Aging_Ajustado_D+'].astype(str).str.extract(r'D\+(\d+)', expand=False), errors='coerce')
        for i in range(3):
            grupos[f'd{i}'] = aging.eq(i).fillna(False)
    if (grupos[['d0', 'd1', 'd2']].sum(axis=1) > 1).any():
        raise ValueError('Faixas de SLA sobrepostas')
    # Cards: len(base). Gráfico/rankings: Pedido.count(), como no dashboard.
    grupos['total'] = 1
    grupos['pedidos'] = df[pedido].notna().astype('int8') if set(flags).issubset(df.columns) else 1
    return grupos.groupby(['dia', 'cd', 'empresa'], as_index=False, sort=False)[['total', 'pedidos', 'd0', 'd1', 'd2']].sum()


def _carregar_sf(repositorio, branch, arquivo, marcador):
    meta = obter_metadados_fonte('Separação e Faturamento', repositorio, branch, arquivo, marcador)
    return _carregar_sf_versao(repositorio, branch, arquivo, marcador, _sha_fonte(meta), meta)


@st.cache_data(max_entries=2, show_spinner=False)
def _carregar_sf_versao(repositorio, branch, arquivo, marcador, sha, _meta):
    # Usa o Parquet do dashboard e guarda em cache apenas o resumo diário.
    conteudo = _baixar_fonte_github(_meta, repositorio, branch, (5, 30))
    return _preparar_sf(pd.read_parquet(io.BytesIO(conteudo)))


def _resumo_sf(base, cd, empresa):
    mes = base['dia'].max().to_period('M')
    recorte = base
    for campo, selecao in [('cd', cd), ('empresa', empresa)]:
        if selecao != 'Consolidado':
            recorte = recorte[recorte[campo].eq(_chave_eas(selecao))]
    periodo = recorte['dia'].dt.to_period('M')
    atual = recorte[periodo.eq(mes)]
    total = int(atual['total'].sum())
    anterior = int(recorte.loc[periodo.eq(mes - 1), 'total'].sum())
    faixas = atual[['d0', 'd1', 'd2']].sum().cumsum()
    sla = [float(x / total * 100) if total else None for x in faixas]
    meta = _meta_sf(mes, empresa)
    diario = atual.groupby('dia')[['pedidos', 'd0', 'd1', 'd2']].sum().reset_index()
    diario = diario[diario['pedidos'].gt(0)].copy()
    for i in range(3):
        diario[f'Até D+{i}'] = (diario[[f'd{j}' for j in range(i + 1)]].sum(axis=1) / diario['pedidos'] * 100).round(2)
    diario['Período'] = diario['dia'].dt.strftime('%d/%m')
    diario['Meta'] = meta
    ranking = {}
    for campo in ('cd', 'empresa'):
        grupos = atual[atual[campo].ne('')].groupby(campo)[['pedidos', 'd0', 'd1']].sum()
        grupos = grupos[grupos['pedidos'].gt(0)].copy()
        grupos['sla'] = ((grupos['d0'] + grupos['d1']) / grupos['pedidos'] * 100).round(2)
        ranking[campo] = grupos.sort_values(['sla', 'pedidos'], ascending=[False, False], kind='stable')
    return mes, total, anterior, sla, meta, diario, ranking


def _percentual_sf(valor):
    return '—' if valor is None else f'{valor:.2f}%'.replace('.', ',')


def _destaques_sf(rankings, nomes_cd, nomes_empresa, erro):
    cards = []
    for campo, melhor, atencao, nomes in [
        ('cd', '🏆 MELHOR CD', '⚠️ CD EM ATENÇÃO', nomes_cd),
        ('empresa', '🏆 MELHOR EMPRESA', '⚠️ EMPRESA EM ATENÇÃO', nomes_empresa),
    ]:
        rank = rankings.get(campo)
        motivo = erro or ('Sem dados no recorte' if rank is None or rank.empty else 'Sem comparação no recorte')
        if rank is None or len(rank) < 2:
            cards.extend([(melhor, '—', motivo, ''), (atencao, '—', motivo, '')])
            continue
        if rank.iloc[0]['sla'] == rank.iloc[-1]['sla']:
            cards.extend([(melhor, '—', 'Empate no SLA D+1', ''), (atencao, '—', 'Empate no SLA D+1', '')])
            continue
        for titulo, linha, classe in [(melhor, rank.iloc[0], 'good'), (atencao, rank.iloc[-1], 'bad')]:
            nome = nomes.get(linha.name, linha.name.title())
            qtd = f"{int(linha['pedidos']):,}".replace(',', '.')
            cards.append((titulo, nome, f"SLA D+1 {_percentual_sf(linha['sla'])} • {qtd} pedidos", classe))
    return cards


def _preparar_canal_vermelho(df):
    df = df.rename(columns=lambda c: str(c).strip())
    data_col = "Referencia" if "Referencia" in df else "Data Pedido"
    flag_col = "CV" if "CV" in df else "Canal Vermelho"
    if not {data_col, flag_col, "Pedido", "CD Origem", "Empresa Padrao"}.issubset(df.columns):
        raise ValueError("Colunas obrigatórias de Canal Vermelho não localizadas")
    data = df[data_col]
    if pd.api.types.is_datetime64_any_dtype(data):
        datas = pd.to_datetime(data, errors="coerce")
    else:
        texto = data.astype("string").str.strip()
        numeros = pd.to_numeric(texto, errors="coerce")
        serial = numeros.between(1, 100000).fillna(False)
        datas = pd.to_datetime(texto.where(~serial), dayfirst=True, format="mixed", errors="coerce")
        datas.loc[serial] = pd.to_datetime(numeros.loc[serial].astype(float), unit="D", origin="1899-12-30", errors="coerce")
    mes = datas.dt.to_period("M")
    if not mes.notna().any():
        raise ValueError("Datas de pedido não localizadas")
    atual = pd.Timestamp.now(tz="America/Sao_Paulo").tz_localize(None).to_period("M")
    referencia = atual if mes.eq(atual).any() else mes.max()
    janela = pd.period_range(end=referencia, periods=6, freq="M")
    filtro = mes.isin(janela)
    dados = df.loc[filtro]
    base = pd.DataFrame({"mes": mes.loc[filtro]})
    for destino, origem in [("cd", "CD Origem"), ("empresa", "Empresa Padrao")]:
        valores = dados[origem].fillna("").astype(str)
        base[destino] = valores.map({v: _chave_eas(v) for v in valores.unique()})
    pedidos = dados["Pedido"].astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    base["pedido"] = pedidos.mask(pedidos.isin(["", "nan", "None", "<NA>"]))
    flags = dados[flag_col].fillna("").astype(str)
    base["vermelho"] = flags.map({v: _chave_eas(v) for v in flags.unique()}).isin(["sim", "s", "yes", "1", "true"])
    dia_raw = dados["Data Pedido"] if "Data Pedido" in dados else None
    if dia_raw is not None:
        dia_texto = dia_raw.astype("string").str.strip()
        serial = pd.to_numeric(dia_texto, errors="coerce")
        eh_serial = serial.between(1, 100000).fillna(False)
        dia = pd.to_datetime(dia_texto.where(~eh_serial), dayfirst=True, format="mixed", errors="coerce")
        dia.loc[eh_serial] = pd.to_datetime(serial.loc[eh_serial].astype(float), unit="D", origin="1899-12-30", errors="coerce")
        base["dia_cv"] = dia.dt.normalize().where(base["vermelho"])
    else:
        base["dia_cv"] = pd.NaT
    base = base.dropna(subset=["pedido"])
    base = base.groupby(["mes", "cd", "empresa", "pedido", "dia_cv"], dropna=False, as_index=False, sort=False)["vermelho"].max()
    return base, referencia


def _carregar_canal_vermelho(repositorio, branch, arquivo, marcador):
    meta = obter_metadados_fonte("Pedidos Canal Vermelho", repositorio, branch, arquivo, marcador)
    return _carregar_canal_vermelho_versao(repositorio, branch, meta["Arquivo"],
                                           marcador, _sha_fonte(meta), meta)


@st.cache_data(max_entries=2, show_spinner=False)
def _carregar_canal_vermelho_versao(repositorio, branch, arquivo, marcador, sha, _meta):
    conteudo = _baixar_fonte_github(_meta, repositorio, branch, (5, 30))
    return _preparar_canal_vermelho(pd.read_parquet(io.BytesIO(conteudo), engine="pyarrow"))


def _resumir_canal_vermelho(base, referencia, cd, empresa):
    recorte = base
    for campo, selecao in [("cd", cd), ("empresa", empresa)]:
        if selecao != "Consolidado":
            recorte = recorte[recorte[campo].eq(_chave_eas(selecao))]
    # Na visão consolidada, o mesmo pedido ainda deve contar uma vez por mês.
    unicos = recorte.groupby(["mes", "pedido"], sort=False)["vermelho"].max()
    resumo = unicos.groupby(level="mes").agg(total="size", com="sum")
    resumo["dias_cv"] = recorte.groupby("mes")["dia_cv"].nunique().reindex(resumo.index, fill_value=0)
    janela = pd.period_range(end=referencia, periods=6, freq="M")
    return resumo.reindex(janela, fill_value=0)


def _recorte_por_localidade(base, cd, empresa):
    recorte = base[~base["cd"].isin({"", "nao informado", "undefined", "nan", "none", "na", "n a"})]
    for campo, selecao in (("cd", cd), ("empresa", empresa)):
        if selecao != "Consolidado":
            recorte = recorte[recorte[campo].eq(_chave_eas(selecao))]
    return recorte


def _sla_d1_por_localidade(base, mes, cd, empresa):
    recorte = _recorte_por_localidade(base[base["dia"].dt.to_period("M").eq(mes)], cd, empresa)
    # Usa o mesmo denominador do card SLA Ate D+1 da Visao Geral.
    dados = recorte.groupby("cd", as_index=False).agg(total=("total", "sum"), d0=("d0", "sum"), d1=("d1", "sum"))
    dados["quantidade"] = dados["d0"] + dados["d1"]
    return dados[["cd", "total", "quantidade"]]


def _canal_vermelho_por_localidade(base, mes, cd, empresa):
    recorte = _recorte_por_localidade(base[base["mes"].eq(mes)], cd, empresa)
    # O mesmo pedido pode ter varias linhas, mas conta uma vez em cada CD.
    pedidos = recorte.groupby(["cd", "pedido"], as_index=False, sort=False)["vermelho"].max()
    return pedidos.groupby("cd", as_index=False).agg(total=("pedido", "size"), quantidade=("vermelho", "sum"))


def _exibir_barras_localidade(titulo, dados, referencia, contexto, nomes_cd, erro, canal_vermelho=False):
    metrica = "Canal Vermelho" if canal_vermelho else "SLA D+1"
    legenda = f"{metrica} (%)"
    descricao = "Pedidos com Canal Vermelho / pedidos únicos" if canal_vermelho else "Separados e faturados até D+1 (D+0 + D+1)"
    competencia = referencia.strftime("%m/%Y") if referencia is not None else ""
    subtitulo = " • ".join(filter(None, (descricao, competencia, contexto)))
    st.markdown(f'<div class="cio-panel-title">{html.escape(titulo)}</div>'
                f'<div class="cio-panel-sub">{html.escape(subtitulo)}</div>', unsafe_allow_html=True)
    if erro or dados.empty:
        st.markdown(f'<div class="cio-highlight">{html.escape(erro or "Sem pedidos por localidade para os filtros selecionados.")}</div>', unsafe_allow_html=True)
        return

    dados = dados.copy()
    dados["Localidade"] = dados["cd"].map(lambda v: nomes_cd.get(v, v.title()))
    dados["Taxa"] = 100 * dados["quantidade"] / dados["total"]
    dados["Percentual"] = dados["Taxa"].map(_percentual_sf)
    ordem = dados.sort_values(["Taxa", "Localidade"], ascending=[False, True])["Localidade"].tolist()
    # Aproxima o eixo de Canal Vermelho para que taxas baixas continuem legiveis.
    maximo = float(dados["Taxa"].max())
    limite = (next((v for v in (1, 2, 5, 10, 20, 40, 60, 80) if maximo <= 0.9 * v), 100)
              if canal_vermelho else 100)
    ticks = [limite * i / 4 for i in range(5)]
    eixo = alt.Scale(domain=[0, limite], nice=False)
    base = alt.Chart(dados).encode(
        x=alt.X("Taxa:Q", scale=eixo, axis=alt.Axis(title=None, values=ticks,
                labelExpr="replace(datum.label, '.', ',') + '%'", labelColor="#e5dce0", gridColor="#362329")),
        y=alt.Y("Localidade:N", sort=ordem, axis=alt.Axis(title=None, labelColor="#f2f4f7", labelLimit=150)),
        tooltip=["Localidade:N", alt.Tooltip("Percentual:N", title=metrica),
                 alt.Tooltip("quantidade:Q", title="Pedidos com Canal Vermelho" if canal_vermelho else "Pedidos até D+1"),
                 alt.Tooltip("total:Q", title="Pedidos avaliados")],
    )
    escala = (alt.Scale(domain=[0, limite], range=["#8e1826", "#e72e45"]) if canal_vermelho
              else alt.Scale(domain=[0, 100], scheme="redyellowgreen"))
    barras = base.mark_bar(cornerRadiusEnd=4).encode(
        color=alt.Color("Taxa:Q", title=legenda, scale=escala,
                        legend=alt.Legend(labelColor="#e5dce0", titleColor="#e5dce0")),
    )
    corte = 0.24 * limite
    dentro = base.transform_filter(f"datum.Taxa >= {corte}").mark_text(
        align="right", dx=-7, fontWeight="bold", color="#fff").encode(text="Percentual:N")
    if not canal_vermelho:
        dentro = dentro.encode(color=alt.condition("datum.Taxa >= 86 || datum.Taxa <= 25",
                                                  alt.value("#fff"), alt.value("#191217")))
    fora = base.transform_filter(f"datum.Taxa < {corte}").mark_text(
        align="left", dx=5, fontWeight="bold", color="#f2f4f7").encode(text="Percentual:N")
    grafico = (barras + dentro + fora).properties(height=max(90, 29 * len(dados))).configure_view(
        stroke=None).configure(background="#100c0f")
    st.altair_chart(grafico, use_container_width=True, theme=None)


def _exibir_sla_d2_por_cd(dados, referencia, contexto, nomes_cd, erro):
    st.markdown('<div class="cio-panel-title">NÍVEL DE SERVIÇO DOS OPLs • SLA D+2 POR CD ORIGEM</div>', unsafe_allow_html=True)
    competencia = referencia.strftime("%m/%Y") if referencia is not None else "indisponível"
    st.caption(f"Competência: {competencia} • {contexto}")
    if dados is None or dados.empty:
        st.info(erro or "Sem registros com lead time válido por CD de origem neste recorte.")
        return
    dados = dados.copy()
    dados["CD Origem"] = [nomes_cd.get(chave, nome) for chave, nome in zip(dados["cd"], dados["nome_cd"])]
    dados["Percentual"] = dados["SLA"].map(lambda v: f"{v:.1f}%".replace(".", ","))
    base = alt.Chart(dados).encode(
        x=alt.X("SLA:Q", scale=alt.Scale(domain=[0,100], nice=False), axis=alt.Axis(title=None, values=[0,25,50,75,100], labelExpr="datum.label + '%'", labelColor="#e5dce0", gridColor="#362329")),
        y=alt.Y("CD Origem:N", sort=alt.SortField(field="SLA", order="descending"), axis=alt.Axis(title=None, labelColor="#f2f4f7", labelLimit=150)),
        tooltip=["CD Origem:N", alt.Tooltip("Percentual:N", title="SLA D+2"),
                 alt.Tooltip("Registros:Q", title="Registros com lead time válido")],
    )
    barras = base.mark_bar(cornerRadiusEnd=4).encode(color=alt.Color("SLA:Q", title="SLA D+2 (%)", scale=alt.Scale(domain=[0,100], scheme="redyellowgreen"), legend=alt.Legend(labelColor="#e5dce0", titleColor="#e5dce0")))
    rotulos = base.mark_text(align="right", dx=-7, fontWeight="bold", color="#fff").transform_filter("datum.SLA >= 86 || (datum.SLA >= 18 && datum.SLA <= 25)").encode(text="Percentual:N")
    rotulos_claros = base.mark_text(align="right", dx=-7, fontWeight="bold", color="#191217").transform_filter("datum.SLA > 25 && datum.SLA < 86").encode(text="Percentual:N")
    rotulos_fora = base.mark_text(align="left", dx=5, fontWeight="bold", color="#fff").transform_filter(
        "datum.SLA < 18").encode(text="Percentual:N")
    grafico = (barras + rotulos + rotulos_claros + rotulos_fora).properties(height=max(90, 29*len(dados))).configure_view(stroke=None).configure(background="#100c0f")
    st.altair_chart(grafico, use_container_width=True)


def _resumo_variacao_faturas(resumo, erro):
    valor, detalhe = _itens_cards_faturas(resumo)[5][1:3]
    if erro:
        detalhe = erro
    elif resumo.get("referencia") is not None:
        detalhe = f"{resumo['referencia'].strftime('%m/%Y')} • {detalhe}"
    return "Variação mensal das faturas", valor, detalhe, ""


def _resumo_executivo_canal_vermelho(resumo, erro):
    neutro = ("Canal Vermelho", "Sem resultado disponível", erro or "Sem pedidos no mês de referência", "")
    if resumo.empty or not resumo.iloc[-1]["total"]:
        return neutro
    atual, anterior = resumo.iloc[-1], resumo.iloc[-2]
    pct = 100 * atual["com"] / atual["total"]
    texto = f"{_percentual_sf(pct)} dos pedidos"
    if not anterior["total"]:
        return "Canal Vermelho", texto, "Sem comparativo mensal", ""
    pct_anterior = 100 * anterior["com"] / anterior["total"]
    delta = pct - pct_anterior
    detalhe = f"Mês anterior: {_percentual_sf(pct_anterior)} • {delta:+.2f} p.p.".replace(".", ",").replace("p,p,", "p.p.")
    return "Canal Vermelho", texto, detalhe, "bad" if delta > 0 else "good" if delta < 0 else ""


def _resumo_ocupacao_cds(df, cd, empresa, competencia=None):
    df = df.rename(columns=lambda c: str(c).strip())
    data, unidade, companhia = "MÊS_ANO_REFERÊNCIA", "Unidade", "Empresa"
    ocup, cap = "Ocupação Total", "Capacidade Total"
    if not {data, unidade, companhia, ocup, cap}.issubset(df.columns):
        raise ValueError("Colunas obrigatórias de ocupação não encontradas")
    datas = pd.to_datetime(df[data], errors="coerce")
    referencia = datas.max()
    if pd.isna(referencia):
        raise ValueError("Competência de ocupação não identificada")
    if competencia is not None:
        referencia = competencia.to_timestamp()
    mascara = datas.dt.to_period("M").eq(referencia.to_period("M"))
    if cd != "Consolidado":
        mascara &= df[unidade].fillna("").map(_chave_eas).eq(_chave_eas(cd))
    if empresa != "Consolidado":
        mascara &= df[companhia].fillna("").map(_chave_eas).eq(_chave_eas(empresa))
    recorte = df.loc[mascara, [unidade, ocup, cap]].dropna(subset=[unidade]).copy()
    recorte["CD"] = recorte[unidade].astype(str).str.strip()
    recorte = recorte[recorte["CD"].ne("")].copy()
    for coluna in (ocup, cap):
        recorte[coluna] = pd.to_numeric(recorte[coluna], errors="coerce").replace([float("inf"), -float("inf")], 0).fillna(0)
    resumo = recorte.groupby("CD", as_index=False)[[ocup, cap]].sum()
    resumo = resumo[resumo[cap].gt(0)].copy()
    resumo["Ocupação"] = 100 * resumo[ocup] / resumo[cap]
    resumo["Faixa ocupação"] = "Adequada"
    resumo.loc[resumo["Ocupação"].lt(75), "Faixa ocupação"] = "Baixa"
    resumo.loc[resumo["Ocupação"].gt(90), "Faixa ocupação"] = "Crítica"
    resumo["Rótulo"] = resumo["Ocupação"].map(lambda v: f"{v:.2f}%".replace(".", ","))
    return resumo, referencia


def _ler_ocupacao_cds(cd, empresa):
    nome = "Taxa de Ocupação dos CDs"
    fonte = FONTES_REMOTAS[nome]
    base = carregar_base_github(nome, fonte["repositorio"], fonte["branch"], fonte["arquivo"],
                               fonte["formato"], "configurado" if _github_token() else "publico", guia="Ocupação")
    return _resumo_ocupacao_cds(base, cd, empresa)


def _resumo_executivo_ocupacao(ocupacao, referencia, erro):
    if ocupacao.empty:
        return "Capacidade", "Sem resultado disponível", erro or "Sem capacidade válida no recorte", ""
    maior = ocupacao.loc[ocupacao["Ocupação"].idxmax()]
    criticos = int(ocupacao["Ocupação"].gt(90).sum())
    detalhe = f"Maior ocupação: {maior['CD']} ({maior['Rótulo']}) • {referencia.strftime('%m/%Y')}"
    return "Capacidade", f"{criticos} CD(s) acima de 90%", detalhe, "bad" if criticos else "good"


def diagnosticar_base(df):
    datas_candidatas = []
    palavras_data = ("data", "dt ", "date", "emissão", "emissao", "criação", "criacao")
    for coluna in df.columns:
        if any(palavra in str(coluna).lower() for palavra in palavras_data):
            serie = pd.to_datetime(df[coluna], errors="coerce", dayfirst=True)
            if serie.notna().any(): datas_candidatas.append((str(coluna), serie.max()))
    coluna_data, data_maxima = (max(datas_candidatas, key=lambda x: x[1]) if datas_candidatas else (None, None))
    return {
        "Linhas": int(len(df)),
        "Colunas": int(len(df.columns)),
        "Coluna de data": coluna_data or "Não identificada",
        "Data máxima": data_maxima.strftime("%d/%m/%Y") if data_maxima is not None and not pd.isna(data_maxima) else "Não identificada",
    }


@st.cache_data(ttl=60, max_entries=4, show_spinner=False)
def _diagnostico_cota_github(chave_credencial, _headers):
    # Diagnostico sob demanda, separado das consultas aos arquivos.
    tem_token = "Authorization" in _headers
    try:
        resposta = requests.get("https://api.github.com/rate_limit", headers=_headers,
                                timeout=(4, 10), allow_redirects=False)
        status = resposta.status_code
        if status == 401:
            return {"erro": "O GitHub não aceitou o GITHUB_TOKEN. Confira se ele está válido nos Secrets do Streamlit."}
        if status in (403, 429):
            espera = _github_numero(resposta.headers.get("Retry-After"))
            reset = _github_numero(resposta.headers.get("X-RateLimit-Reset"))
            ate = max(time.time() + max(60, espera), reset)
            with _github_estado_atual(_headers)["lock"]:
                estado = _github_estado_atual(_headers)
                estado["diagnostico_ate"] = max(ate, estado.get("diagnostico_ate", 0))
            return {"erro": f"GitHub recusou o diagnóstico (HTTP {status}). Aguarde antes de tentar novamente."}
        if status != 200:
            return {"erro": f"O GitHub respondeu com HTTP {status}. A cota não foi confirmada."}
        core = resposta.json()["resources"]["core"]
        horario = datetime.fromtimestamp(int(core["reset"]), timezone.utc).astimezone(ZoneInfo("America/Sao_Paulo"))
        return {"autenticado": tem_token, "limite": int(core["limit"]),
                "saldo": int(core["remaining"]), "reinicio": horario.strftime("%d/%m/%Y %H:%M:%S")}
    except (requests.RequestException, KeyError, TypeError, ValueError, OverflowError, OSError):
        return {"erro": "Não foi possível confirmar a cota com o GitHub. Nenhuma base foi baixada pelo diagnóstico."}


def _exibir_diagnostico_cota_github():
    headers = _github_headers()
    estado = _github_estado_atual(headers)
    with estado["lock"]:
        ate = estado.get("diagnostico_ate", 0)
        if ate > time.time():
            horario = datetime.fromtimestamp(ate, timezone.utc).astimezone(ZoneInfo("America/Sao_Paulo"))
            st.warning(f"Aguarde para repetir o teste. Próxima tentativa a partir de {horario:%H:%M:%S} (Brasília).")
            return
        chave = hashlib.sha256(headers.get("Authorization", "").encode()).hexdigest()
        dados = _diagnostico_cota_github(chave, headers)
    if "erro" in dados:
        st.warning(dados["erro"])
        return
    st.caption("Consulta autenticada: GITHUB_TOKEN aceito pelo GitHub." if dados["autenticado"] else
               "Consulta sem autenticação: o portal não encontrou GITHUB_TOKEN nos Secrets.")
    cota, saldo, reinicio = st.columns(3)
    cota.metric("Limite primário por hora", dados["limite"])
    saldo.metric("Consultas restantes", dados["saldo"])
    reinicio.metric("Renovação da janela (Brasília)", dados["reinicio"])
    st.caption("Cota REST principal (core). Este teste não verifica permissões nos repositórios nem mede limites secundários.")


def exibir_fontes_dados():
    st.markdown('<div class="overview-title">Fontes de dados do GitHub</div>', unsafe_allow_html=True)
    st.caption("A versão dos arquivos é consultada sob demanda. Use o botão para verificar agora.")
    c1, teste, c2 = st.columns([1, 1, 3])
    with c1:
        if st.button("Atualizar fontes agora", use_container_width=True, key="atualizar_fontes_remotas"):
            _limpar_metadados_fontes()
    with c2:
        st.caption("Para repositórios privados, configure GITHUB_TOKEN nos Secrets do Streamlit com permissão somente de leitura.")
    with teste:
        diagnosticar = st.button("Testar limite do GitHub", use_container_width=True, key="testar_cota_api")
    if diagnosticar:
        _exibir_diagnostico_cota_github()
        st.button("Voltar às fontes", key="voltar_diagnostico_cota")
        return
    registros=[]
    pausas = set()
    token_marcador = "configurado" if _github_token() else "publico"
    for nome, fonte in FONTES_REMOTAS.items():
        try:
            registro = obter_metadados_fonte(nome, fonte["repositorio"], fonte["branch"], fonte["arquivo"], token_marcador)
            if registro.get("Pausa"):
                pausas.add(registro["Pausa"])
            registros.append(registro)
        except _GitHubLimite as exc:
            pausas.add(str(exc))
            registros.append({"Indicador": nome, "Repositório": fonte["repositorio"],
                              "Arquivo": fonte["arquivo"], "Formato": fonte["formato"],
                              "Tamanho (MB)": None, "Status": "Aguardando liberação do GitHub"})
        except Exception as exc:
            registros.append({"Indicador":nome,"Repositório":fonte["repositorio"],"Arquivo":fonte["arquivo"],"Formato":fonte["formato"],"Tamanho (MB)":None,"Download":None,"SHA":None,"Status":f"Indisponível: {str(exc)[:120]}"})
    df_status=pd.DataFrame(registros)
    disponiveis=int((df_status["Status"]=="Disponível").sum())
    if pausas:
        st.warning(next(iter(pausas)) + " Os indicadores podem usar a última base já carregada no cache.")
    k1,k2,k3=st.columns(3)
    k1.metric("Fontes configuradas", len(df_status))
    k2.metric("Disponíveis", disponiveis)
    if pausas:
        pendentes = int(df_status["Status"].isin([_GITHUB_STATUS_CACHE, "Aguardando liberação do GitHub"]).sum())
        k3.metric("Com falha", len(df_status) - disponiveis - pendentes)
    else:
        k3.metric("Com falha", len(df_status) - disponiveis)
    st.dataframe(df_status[["Indicador","Repositório","Arquivo","Formato","Tamanho (MB)","Status"]],use_container_width=True,hide_index=True)
    st.markdown("### Diagnóstico de uma base")
    selecionado=st.selectbox("Indicador",list(FONTES_REMOTAS.keys()),key="fonte_diagnostico")
    if st.button("Carregar e analisar base selecionada",type="primary",use_container_width=True,key="analisar_fonte_remota"):
        fonte=FONTES_REMOTAS[selecionado]
        try:
            with st.spinner(f"Baixando e analisando {selecionado}..."):
                df=carregar_base_github(selecionado,fonte["repositorio"],fonte["branch"],fonte["arquivo"],fonte["formato"],token_marcador)
            diagnostico=diagnosticar_base(df)
            cols=st.columns(4)
            for col,(rotulo,valor) in zip(cols,diagnostico.items()): col.metric(rotulo,valor)
            st.dataframe(df.head(50),use_container_width=True,hide_index=True)
        except Exception as exc:
            st.error(f"Não foi possível carregar a base: {exc}")


def catalogo_visao_geral():
    hoje = datetime.now(FUSO_BRASILIA).date()
    meses = {"janeiro":1,"fevereiro":2,"março":3,"abril":4,"maio":5,"junho":6,"julho":7,"agosto":8,"setembro":9,"outubro":10,"novembro":11,"dezembro":12}
    resultado=[]
    for area,itens in INDICADORES.items():
        for item in itens:
            periodicidade=item.get("periodicidade") or "A definir"
            ultima=item.get("ultima_atualizacao") or "-"
            data_ref=None
            try:
                if ultima.count("/")==2 and " a " not in ultima.lower(): data_ref=datetime.strptime(ultima,"%d/%m/%Y").date()
                else:
                    for nome,numero in meses.items():
                        if nome in ultima.lower():
                            ano=int(ultima.split("/")[-1]); data_ref=(datetime(ano+1,1,1)-timedelta(days=1)).date() if numero==12 else (datetime(ano,numero+1,1)-timedelta(days=1)).date(); break
            except (ValueError,TypeError): data_ref=None
            if "constru" in periodicidade.lower() or not item.get("url"): situacao="Em construção"
            elif data_ref and (hoje-data_ref).days>45: situacao="Revisar atualização"
            else: situacao="Disponível"
            resultado.append({"Área":area,"Indicador":item["titulo"],"Periodicidade":periodicidade,"Última atualização":ultima,"Situação":situacao,"Ícone":item.get("icone") or "📊"})
    return resultado


def card_executivo(titulo,valor,detalhe,classe=""):
    st.markdown(f'<div class="overview-kpi {classe}"><div class="overview-kpi-label">{html.escape(str(titulo))}</div><div class="overview-kpi-value">{html.escape(str(valor))}</div><div class="overview-kpi-detail">{html.escape(str(detalhe))}</div></div>',unsafe_allow_html=True)




class _CioSemDados(ValueError):
    pass


def _cio_filtros(base, cd, empresa, coluna_cd, coluna_empresa):
    for coluna, selecao, rotulo in ((coluna_cd, cd, "CD"), (coluna_empresa, empresa, "empresa")):
        if selecao != "Consolidado":
            if coluna is None or coluna not in base:
                raise _CioSemDados(f"Filtro de {rotulo} indisponível nesta base.")
            base = base[base[coluna].map(_chave_eas).eq(_chave_eas(selecao))]
    return base


def _cio_coluna(base, *nomes, ultima=False):
    encontradas = []
    for nome in nomes:
        chave = _chave_eas(nome)
        for coluna in base.columns:
            identificador = _chave_eas(coluna)
            if (identificador == chave or identificador.startswith(chave + " ")) and coluna not in encontradas:
                encontradas.append(coluna)
    return encontradas[-1 if ultima else 0] if encontradas else None


def _cio_diario_opl(recorte, lead, expedicao, entrega, competencia):
    # Uma unica data-base por serie, sem misturar expedicao com entrega.
    for coluna in (expedicao, entrega, _coluna_eas(recorte, "Data Pedido")):
        if coluna is None:
            continue
        dia = _cio_data_operacional(recorte.loc[lead.index, coluna]).dt.normalize()
        usa = dia.dt.to_period("M").eq(competencia)
        if not usa.any():
            continue
        dados = pd.DataFrame({"dia": dia[usa], "D2": lead[usa].le(2), "D4": lead[usa].le(4)})
        diario = dados.groupby("dia", as_index=False).agg(
            **{"SLA D+2": ("D2", "mean"), "SLA D+4": ("D4", "mean"), "Registros": ("D2", "size")})
        diario[["SLA D+2", "SLA D+4"]] *= 100
        diario["Per\u00edodo"] = diario["dia"].dt.strftime("%d/%m")
        return diario, str(coluna)
    return pd.DataFrame(), ""


def _cio_data_operacional(serie):
    if pd.api.types.is_datetime64_any_dtype(serie):
        return pd.to_datetime(serie, errors="coerce")
    texto = serie.astype("string").str.strip()
    numero = pd.to_numeric(texto, errors="coerce")
    serial = numero.between(20000, 80000).fillna(False)
    iso = texto.str.match(r"^\d{4}-\d{2}-\d{2}", na=False)
    data = pd.to_datetime(texto.where(~serial & ~iso), errors="coerce", format="mixed", dayfirst=True)
    data.loc[iso] = pd.to_datetime(texto[iso], errors="coerce", format="mixed")
    data.loc[serial] = pd.to_datetime(numero[serial].astype(float), unit="D", origin="1899-12-30", errors="coerce")
    return data


CIO_META_OPL_D2 = 95.0  # Referencia de desempenho ja usada pelo painel, nao um resultado.


def _cio_resumo_opl(base, cd, empresa, competencia=None):
    # Mesmas colunas, prioridade e denominadores do painel dos OPLs.
    base = base.dropna(how="all").copy()
    colunas, usadas = [], set()
    for coluna in base.columns:
        nome = str(coluna).strip()
        unico, i = nome, 2
        while unico in usadas:
            unico = f"{nome}__{i}"
            i += 1
        colunas.append(unico)
        usadas.add(unico)
    base.columns = colunas
    origem = _cio_coluna(base, "CD Origem")
    pedido = _cio_coluna(base, "Pedido")
    companhia = _cio_coluna(base, "Empresa ICG")
    transporte = _cio_coluna(base, "Transporte")
    lead_col = _cio_coluna(base, "Dias Realizado Total", ultima=True)
    entrega = _cio_coluna(base, "Data Entrega")
    expedicao = _cio_coluna(base, "Data Expedicao")
    ref = _cio_coluna(base, "Mes Referencia", "Data Expedicao", "Data Entrega", "Data Pedido")
    if not origem or not ref:
        raise _CioSemDados("CD Origem ou data de referência não identificados na base dos OPLs.")
    if lead_col:
        lead = pd.to_numeric(base[lead_col], errors="coerce")
    elif entrega and expedicao:
        lead = (pd.to_datetime(base[entrega], errors="coerce") - pd.to_datetime(base[expedicao], errors="coerce")).dt.days
    else:
        raise _CioSemDados("Lead time não identificado na base dos OPLs.")
    mes = pd.to_datetime(base[ref], errors="coerce").dt.to_period("M")
    referencia = mes.max() if competencia is None else competencia
    if pd.isna(referencia):
        raise _CioSemDados("Sem competência válida na base dos OPLs.")
    recorte = base[mes.eq(referencia)]
    if transporte:
        tipo = base[transporte].astype(str).str.strip().str.upper()
        padrao = tipo.isin({"CORREIOS", "TRANSPORTADORA"})
        if padrao.any():
            recorte = recorte[padrao.loc[recorte.index]]
    recorte = _cio_filtros(recorte, cd, empresa, origem, companhia)
    lead = lead.loc[recorte.index]
    validos = lead.ge(0) & lead.lt(float("inf"))
    lead = lead[validos]
    if lead.empty:
        return referencia, {}
    d2, d4 = lead.le(2).mean() * 100, lead.le(4).mean() * 100
    volume = recorte.loc[validos, pedido].astype(str).nunique() if pedido else len(lead)
    # O gráfico usa os mesmos registros válidos e filtros dos cards, sem reler a fonte.
    nomes = recorte.loc[validos, origem].astype("string").fillna("").str.strip()
    por_cd = pd.DataFrame({"cd": nomes.map(_chave_eas), "nome_cd": nomes, "ate_d2": lead.le(2)})
    por_cd = por_cd[~por_cd["cd"].isin({"", "nan", "none", "undefined", "na", "n a", "nao informado"})]
    por_cd = por_cd.groupby("cd", as_index=False).agg(
        nome_cd=("nome_cd", "first"), SLA=("ate_d2", "mean"), Registros=("ate_d2", "size"))
    por_cd["SLA"] *= 100
    resumo = dict(pedidos=volume, d2=d2, d4=d4, gap=d4-d2,
                  impacto=lead.between(3, 4).sum(), lead=lead.mean(), por_cd=por_cd)
    if competencia is None:
        resumo["diario"], resumo["data_diario"] = _cio_diario_opl(recorte, lead, expedicao, entrega, referencia)
    return referencia, resumo


def _cio_preparar_farol(base):
    import re
    meses = {nome: i for i, nome in enumerate("JAN FEV MAR ABR MAI JUN JUL AGO SET OUT NOV DEZ".split(), 1)}
    partes = []
    dimensoes = [c for c in ("CD_Ajustado", "Empresa_Ajustado", "Considerar volumetria", "Movimento") if c in base]
    for i, coluna in enumerate(base.columns):
        titulo = str(coluna).strip().upper()
        data = re.search(r"([A-Z]{3})/(\d{2})$", titulo)
        if not data or data[1] not in meses:
            continue
        serie = ("real" if titulo.startswith("REAL ") else
                 "opl" if titulo.startswith("FCST (ENVIO OPL) ") else
                 "fcst" if titulo.startswith("FCST ") and not titulo.endswith("(ANT)") else None)
        if serie:
            partes.append(base[dimensoes].assign(mes=pd.Period(year=2000 + int(data[2]), month=meses[data[1]], freq="M"),
                                                serie=serie, valor=pd.to_numeric(base.iloc[:, i], errors="coerce").fillna(0)))
    if not partes:
        raise _CioSemDados("Sem colunas mensais válidas na guia Farol.")
    return pd.concat(partes, ignore_index=True)


def _cio_resumo_farol(base, cd, empresa, competencia=None):
    reais = base.loc[base["serie"].eq("real")].groupby("mes")["valor"].sum()
    ativos = base["valor"].abs().groupby(base["mes"]).sum()
    referencia = reais[reais.gt(0)].index.max() if reais.gt(0).any() else ativos[ativos.gt(0)].index.max()
    if competencia is not None:
        referencia = competencia
    if pd.isna(referencia):
        raise _CioSemDados("Sem competência com movimento na guia Farol.")
    # Filtros padrão do Farol, aplicados na mesma ordem do aplicativo.
    recorte = base
    if "Considerar volumetria" in recorte:
        valores = recorte["Considerar volumetria"].astype(str).str.strip()
        if valores.eq("Sim").any():
            recorte = recorte[valores.eq("Sim")]
    recorte = _cio_filtros(recorte, cd, empresa, "CD_Ajustado", "Empresa_Ajustado")
    if "Movimento" in recorte:
        valores = recorte["Movimento"].astype(str).str.strip()
        if valores.eq("OUT").any():
            recorte = recorte[valores.eq("OUT")]
    totais = recorte[recorte["mes"].eq(referencia)].groupby("serie")["valor"].sum()
    if competencia is not None:
        real, opl = totais.get("real"), totais.get("opl")
        # A preparacao do Farol transforma celulas vazias em zero.
        real = real if real is not None and real > 0 else None
        opl = opl if opl is not None and opl > 0 else None
        desvio = real - opl if real is not None and opl is not None else None
        return referencia, dict(real=real, opl=opl, desvio=desvio,
                                acuracidade=max(0, 1 - abs(desvio) / opl) * 100 if desvio is not None else None)
    real, opl = totais.get("real", 0), totais.get("opl", 0)
    if real <= 0:
        return referencia, {}
    desvio = real - opl
    return referencia, dict(real=real, opl=opl, desvio=desvio,
                            acuracidade=max(0, 1 - abs(desvio) / abs(opl)) * 100 if opl else None)


def _cio_resumo_reversa(base, cd, empresa, competencia=None):
    campos = {"DATA_BASE", "Tipo_recebimento", "SLA_RECEBIMENTO", "CD_CORRIGIDO", "EMPRESA"}
    base = base.rename(columns=lambda c: str(c).strip())
    if not campos.issubset(base.columns):
        raise _CioSemDados("Colunas obrigatórias não localizadas na guia Recebimento Manual.")
    mes = pd.to_datetime(base["DATA_BASE"], errors="coerce").dt.to_period("M")
    referencia = mes.max() if competencia is None else competencia
    if pd.isna(referencia):
        raise _CioSemDados("Sem competência válida na base de recebimentos.")
    tipo = base["Tipo_recebimento"].map(_chave_eas)
    recorte = _cio_filtros(base[mes.eq(referencia) & tipo.eq("reversa massivo")], cd, empresa, "CD_CORRIGIDO", "EMPRESA")
    if recorte.empty:
        return referencia, {}
    sla = pd.to_numeric(recorte["SLA_RECEBIMENTO"], errors="coerce")
    # O denominador dos cards do app inclui todas as linhas filtradas.
    total = len(recorte)
    faixas = [(int(sla.eq(i).sum()), int(sla.le(i).sum())) for i in range(5)]
    acima = int(sla.gt(4).sum())
    return referencia, dict(total=total, faixas=faixas + [(acima, acima)])


_DRE_RESULTADO = {"resultado operacional", "resultado do dre", "lucro prejuizo operacional",
                  "resultado operacional r", "resultado operacional brl"}
_DRE_COMPETENCIA = ("Competencia", "Mes Ano", "Mes Referencia", "Mes",
                    "Periodo", "Data Referencia", "Data Base", "Data", "Referencia")
_DRE_TOTAL = {"consolidado", "total", "total geral", "todos", "todas", "todos os cds", "todas as empresas"}


def _cio_dre_mes(valor):
    import re
    if pd.isna(valor):
        return pd.NaT
    if isinstance(valor, (pd.Timestamp, datetime)):
        return pd.Timestamp(valor).to_period("M")
    texto = str(valor).strip().casefold()
    numerico = re.fullmatch(r"(0?[1-9]|1[0-2])[/.-](\d{4}|\d{2})", texto)
    if numerico:
        ano = int(numerico[2])
        return pd.Period(year=ano + (2000 if ano < 100 else 0), month=int(numerico[1]), freq="M")
    iso = re.fullmatch(r"(\d{4})[-/](0?[1-9]|1[0-2])", texto)
    if iso:
        return pd.Period(year=int(iso[1]), month=int(iso[2]), freq="M")
    nomes = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()
    meses = {chave: i for i, nome in enumerate(nomes, 1) for chave in (nome, nome[:3])}
    partes = re.fullmatch(r"([a-z]+)(?: de)? (\d{2}|\d{4})", _chave_eas(texto))
    if partes and partes[1] in meses:
        ano = int(partes[2])
        return pd.Period(year=ano + (2000 if ano < 100 else 0), month=meses[partes[1]], freq="M")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", texto) or re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", texto):
        data = pd.to_datetime(texto, errors="coerce", dayfirst="/" in texto)
        return data.to_period("M") if pd.notna(data) else pd.NaT
    return pd.NaT


def _cio_dre_valor(valor):
    if pd.isna(valor) or isinstance(valor, bool):
        return float("nan")
    if isinstance(valor, str):
        valor = valor.strip().replace("R$", "").replace("\xa0", "").replace(" ", "")
        if valor.startswith("(") and valor.endswith(")"):
            valor = "-" + valor[1:-1]
        if "," in valor:
            valor = valor.replace(".", "").replace(",", ".")
    numero = pd.to_numeric(valor, errors="coerce")
    return numero if pd.notna(numero) and abs(numero) < float("inf") else float("nan")


def _cio_preparar_dre(arquivo):
    candidatos = []
    with pd.ExcelFile(arquivo, engine="openpyxl") as livro:
        for guia in livro.sheet_names:
            dados = livro.parse(guia, header=None)
            for i in range(min(20, len(dados))):
                titulos = dados.iloc[i]
                corpo = dados.iloc[i + 1:].copy()
                # Mantem os indices das colunas para evitar colisoes em cabecalhos repetidos.
                mapa = {_chave_eas(v): c for c, v in titulos.items() if pd.notna(v)}
                def coluna(*nomes):
                    return next((mapa[_chave_eas(n)] for n in nomes if _chave_eas(n) in mapa), None)
                dims = {campo: c for campo, c in (("cd", coluna("CD Origem", "CD", "Unidade", "Localidade")),
                                                  ("empresa", coluna("Empresa ICG", "Empresa", "Empresa Padrao"))) if c is not None}
                dimensoes = {campo: corpo[c].map(lambda v: _chave_eas(v) if pd.notna(v) else "")
                             for campo, c in dims.items()}
                ref = coluna(*_DRE_COMPETENCIA)
                resultado = next((c for chave, c in mapa.items() if chave in _DRE_RESULTADO), None)
                if ref is not None and resultado is not None:
                    quadro = pd.DataFrame({"mes": corpo[ref].map(_cio_dre_mes), "valor": corpo[resultado].map(_cio_dre_valor), **dimensoes})
                else:
                    # Formato em matriz: linha rotulada Resultado Operacional e meses nas colunas.
                    meses = {c: _cio_dre_mes(v) for c, v in titulos.items()}
                    meses = {c: m for c, m in meses.items() if pd.notna(m)}
                    if not meses:
                        continue
                    rotulos = corpo.loc[:, [c for c in corpo if c not in meses and c not in dims.values()]]
                    linha = rotulos.apply(lambda serie: serie.map(_chave_eas).isin(_DRE_RESULTADO)).any(axis=1)
                    if not linha.any():
                        continue
                    quadro = pd.concat([pd.DataFrame({"mes": mes, "valor": corpo.loc[linha, c].map(_cio_dre_valor),
                                        **{d: serie[linha] for d, serie in dimensoes.items()}})
                                        for c, mes in meses.items()], ignore_index=True)
                quadro = quadro.dropna(subset=["mes", "valor"]).reset_index(drop=True)
                if not quadro.empty:
                    candidatos.append(quadro)
                    break
    if not candidatos:
        raise _CioSemDados("Resultado operacional ou competência não identificados na planilha DRE.")
    if any(not outro.equals(candidatos[0]) for outro in candidatos[1:]):
        raise _CioSemDados("Mais de uma guia com resultado operacional. Valide a fonte do DRE.")
    return candidatos[0]


def _cio_resumo_dre(base, cd, empresa):
    mes = base["mes"].max()
    recorte = _cio_filtros(base, cd, empresa, "cd", "empresa")
    livres = [coluna for coluna, selecao in (("cd", cd), ("empresa", empresa))
              if coluna in recorte and selecao == "Consolidado"]

    def resultado(competencia):
        dados = recorte[recorte["mes"].eq(competencia)]
        if livres:
            total = dados[livres].isin(_DRE_TOTAL)
            consolidados = dados[total.all(axis=1)]
            if not consolidados.empty:
                dados = consolidados
            else:
                dados = dados[~total.any(axis=1)]
                if len(dados) > 1:
                    if dados[livres].eq("").any().any() or dados.duplicated(livres).any():
                        raise _CioSemDados("Há resultados sobrepostos no recorte do DRE.")
                    return dados["valor"].sum()
        if len(dados) > 1:
            raise _CioSemDados("Há resultados sobrepostos no recorte do DRE.")
        return dados["valor"].iloc[0] if not dados.empty else None

    atual = resultado(mes)
    if atual is None:
        return mes, {}
    try:
        anterior = resultado(mes - 1)
    except _CioSemDados:
        anterior = None
    delta = (atual - anterior) / abs(anterior) * 100 if anterior not in (0, None) else None
    return mes, {"resultado": atual, "variacao": delta}


def _cio_card_dre(cd, empresa):
    mes, dados, erro = _cio_ler_live("Resultado do DRE", _cio_resumo_dre, cd, empresa)
    neutro = "#c9bdc0"
    if not dados:
        detalhe = f"Sem resultado no recorte • {mes.strftime('%m/%Y')}" if mes is not None else erro
        return "\u2014", html.escape(detalhe), "Sem comparativo mensal", neutro
    total, delta = dados["resultado"], dados["variacao"]
    valor = f"R$ {_br_fatura(total / 1_000_000)} MM" if abs(total) >= 1_000_000 else f"R$ {_br_fatura(total)}"
    detalhe = f"Resultado operacional • {mes.strftime('%m/%Y')}"
    if delta is None:
        return valor, detalhe, "Sem comparativo mensal", neutro
    seta = "▲ " if delta > 0 else "▼ " if delta < 0 else ""
    texto = f"{seta}{delta:+.1f}% vs mês anterior".replace(".", ",")
    return valor, detalhe, texto, "#20c66b" if delta > 0 else "#ff757d" if delta < 0 else neutro


@st.cache_data(max_entries=6, show_spinner=False)
def _cio_carregar_base_live(nome, repositorio, branch, formato, marcador, sha, _meta):
    arquivo_memoria = io.BytesIO(_baixar_fonte_github(_meta, repositorio, branch, (5, 90)))
    if nome == "Resultado do DRE":
        return _cio_preparar_dre(arquivo_memoria)
    if nome == "Forecast e Realizado":
        df = pd.read_excel(arquivo_memoria, sheet_name="Farol", header=3, engine="openpyxl")
        return _cio_preparar_farol(df)
    if nome == "Recebimento de Usados":
        return pd.read_excel(arquivo_memoria, sheet_name="Recebimento Manual", engine="openpyxl")
    if formato == "parquet":
        return pd.read_parquet(arquivo_memoria)
    return pd.read_excel(arquivo_memoria, engine="openpyxl")


def _cio_ler_live(nome, calcular, cd, empresa):
    fonte = FONTES_REMOTAS[nome]
    try:
        marcador = "configurado" if _github_token() else "publico"
        repo, branch = fonte["repositorio"], fonte["branch"]
        meta = obter_metadados_fonte(nome, repo, branch, fonte["arquivo"], marcador)
        if not meta.get("SHA"):
            raise _CioSemDados("Não foi possível identificar a versão da base.")
        base = _cio_carregar_base_live(nome, repo, branch, fonte["formato"], marcador, meta["SHA"], meta)
        mes, dados = calcular(base, cd, empresa)
        return mes, dados, "" if dados else "Sem dados no recorte."
    except _CioSemDados as exc:
        return None, {}, str(exc)
    except Exception:
        return None, {}, "Fonte indisponível. Consulte Fontes de dados."


def _cio_contexto_live(mes, contexto, mensagem):
    return html.escape(" \u2022 ".join(filter(None, (mes.strftime("%m/%Y") if mes is not None else "", contexto, mensagem))))


def _cio_num(valor, casas=0, sufixo=""):
    return "\u2014" if valor is None else _br_fatura(valor, casas) + sufixo


def _cio_base_historico(nome):
    fonte = FONTES_REMOTAS[nome]
    marcador = "configurado" if _github_token() else "publico"
    args = (fonte["repositorio"], fonte["branch"], fonte["arquivo"])
    formato = fonte["formato"]
    if nome in {"Nível de Serviços dos OPLs", "Forecast e Realizado", "Recebimento de Usados"}:
        meta = obter_metadados_fonte(nome, *args, marcador)
        if not meta.get("SHA"):
            raise _CioSemDados("Não foi possível identificar a versão da base.")
        return _cio_carregar_base_live(nome, *args[:2], formato, marcador, meta["SHA"], meta)
    if nome == "Separação e Faturamento":
        return _carregar_sf(*args, marcador)
    if nome == "Pedidos Canal Vermelho":
        return _carregar_canal_vermelho(*args, marcador)[0]
    if nome == "Valores dos EAs":
        return _carregar_resumo_eas(*args, formato, fonte.get("guia", 0), marcador)
    guia = "Fatura" if nome == "Faturas dos OPLs" else "Ocupação"
    return carregar_base_github(nome, *args, formato, marcador, guia=guia)


def _cio_indicadores_mensais(nome, base, mes, cd, empresa):
    locais = {}
    def taxas_local(dados):
        return {r.cd: float(100 * r.quantidade / r.total) for r in dados.itertuples() if r.total > 0}

    if nome == "Nível de Serviços dos OPLs":
        _, r = _cio_resumo_opl(base, cd, empresa, mes)
        if r:
            locais = dict(zip(r["por_cd"]["cd"], r["por_cd"]["SLA"]))
        return {k: r.get(v) for k, v in (("Pedidos", "pedidos"), ("SLA D+2 (%)", "d2"),
                ("SLA D+4 (%)", "d4"), ("Gap D+4 x D+2 (p.p.)", "gap"),
                ("Impactados D+3/D+4", "impacto"), ("Lead time médio (dias)", "lead"))}, locais
    if nome == "Forecast e Realizado":
        _, r = _cio_resumo_farol(base, cd, empresa, mes)
        return {k: r.get(v) for k, v in (("Realizado", "real"), ("FCST Envio OPL", "opl"),
                ("Desvio Envio OPL", "desvio"), ("Acuracidade (%)", "acuracidade"))}, locais
    if nome == "Recebimento de Usados":
        _, r = _cio_resumo_reversa(base, cd, empresa, mes)
        linhas = {"Recebimentos": r.get("total")}
        for i, rotulo in enumerate(("D+0", "D+1", "D+2", "D+3", "D+4", "Acima de D+4")):
            linhas[f"Recebimentos {rotulo}"] = r["faixas"][i][0] if r else None
            if i < 5:
                linhas[f"Acumulado até {rotulo} (%)"] = 100 * r["faixas"][i][1] / r["total"] if r else None
        return linhas, locais
    if nome == "Separação e Faturamento":
        dados = _cio_filtros(base[base["dia"].dt.to_period("M").eq(mes)], cd, empresa, "cd", "empresa")
        total = dados["total"].sum()
        faixas = dados[["d0", "d1", "d2"]].sum().cumsum()
        locais = taxas_local(_sla_d1_por_localidade(base, mes, cd, empresa))
        return {"Pedidos avaliados": total if total else None, **{
            f"Até D+{i} (%)": 100 * valor / total if total else None for i, valor in enumerate(faixas)}}, locais
    if nome == "Pedidos Canal Vermelho":
        dados = _cio_filtros(base[base["mes"].eq(mes)], cd, empresa, "cd", "empresa")
        pedidos = dados.groupby("pedido")["vermelho"].max()
        locais = taxas_local(_canal_vermelho_por_localidade(base, mes, cd, empresa))
        return {"Pedidos únicos": len(pedidos) if len(pedidos) else None,
                "Pedidos sinalizados": pedidos.sum() if len(pedidos) else None,
                "Canal Vermelho (%)": 100 * pedidos.mean() if len(pedidos) else None}, locais
    if nome == "Valores dos EAs":
        dados = _cio_filtros(base[base["mes"].eq(mes)], cd, empresa, "cd", "empresa")
        return {"Saldo de estoque (R$)": dados["valor"].sum(min_count=1)}, locais
    if nome == "Faturas dos OPLs":
        r = _calcular_resumo_faturas(base, cd, empresa, mes)
        return {k: r.get(v) for k, v in (("Total faturado (R$)", "total"), ("Custo CDs (R$)", "cd"),
                ("Custo EAs (R$)", "ea"), ("Volume", "volume"))}, locais
    dados, _ = _resumo_ocupacao_cds(base, cd, empresa, mes)
    capacidade = dados["Capacidade Total"].sum()
    ocupacao = dados["Ocupação Total"].sum()
    por_cd = dados.groupby(dados["CD"].map(_chave_eas))[["Ocupação Total", "Capacidade Total"]].sum()
    locais = (100 * por_cd["Ocupação Total"] / por_cd["Capacidade Total"]).to_dict()
    return {"Ocupação total": ocupacao if capacidade else None, "Capacidade total": capacidade if capacidade else None,
            "Taxa de ocupação (%)": 100 * ocupacao / capacidade if capacidade else None}, locais


def _cio_exibir_historico(cd, empresa, contexto, nomes_cd):
    atual = pd.Period(pd.Timestamp.now(tz="America/Sao_Paulo").strftime("%Y-%m"), freq="M")
    meses = pd.period_range(end=atual, periods=3, freq="M")
    colunas = [mes.strftime("%m/%Y") for mes in meses]
    st.markdown('<div class="cio-panel-title">COMPARATIVO • ÚLTIMOS 3 MESES</div>', unsafe_allow_html=True)
    st.caption(f"Competências: {colunas[0]} a {colunas[-1]} • {contexto}. O mês atual pode estar parcial. ‘—’ indica falta de dados, não zero.")
    fontes = {
        "SLA e expedição": ("Nível de Serviços dos OPLs", "Separação e Faturamento", "Pedidos Canal Vermelho"),
        "Planejamento e recebimento": ("Forecast e Realizado", "Recebimento de Usados"),
        "Estoque e custos": ("Taxa de Ocupação dos CDs", "Valores dos EAs", "Faturas dos OPLs"),
    }
    tabs = st.tabs(list(fontes) + ["Comparativo por CD"])
    detalhes = {}
    for tab, grupo in zip(tabs, fontes.values()):
        with tab:
            for nome in grupo:
                st.markdown(f'<div class="cio-panel-title">{html.escape(nome.upper())}</div>', unsafe_allow_html=True)
                try:
                    base = _cio_base_historico(nome)
                    mensais = [_cio_indicadores_mensais(nome, base, mes, cd, empresa) for mes in meses]
                except (_CioSemDados, DadosEAsIndisponiveis) as exc:
                    st.info(str(exc))
                    continue
                except Exception:
                    st.info("Não foi possível calcular o histórico desta fonte. Consulte Fontes de dados.")
                    continue
                valores = pd.DataFrame([r[0] for r in mensais], index=colunas).T
                if not valores.notna().any().any():
                    st.info("Sem dados para os filtros e as três competências selecionadas.")
                    continue
                detalhes[nome] = dict(zip(colunas, (r[1] for r in mensais)))
                tabela = valores.astype(object)
                for linha in tabela.index:
                    unidade = "%" if linha.endswith("(%)") else " p.p." if linha.endswith("(p.p.)") else ""
                    prefixo = "R$ " if linha.endswith("(R$)") else ""
                    casas = 2 if unidade or prefixo or linha.endswith("(dias)") else 0
                    tabela.loc[linha] = ["—" if pd.isna(v) else prefixo + _cio_num(v, casas, unidade)
                                         for v in valores.loc[linha]]
                st.dataframe(tabela.rename_axis("Indicador").reset_index(), hide_index=True, use_container_width=True)
    with tabs[-1]:
        tipos = {"SLA D+2 dos OPLs": "Nível de Serviços dos OPLs", "Separação e Faturamento até D+1": "Separação e Faturamento",
                 "Canal Vermelho": "Pedidos Canal Vermelho", "Taxa de ocupação": "Taxa de Ocupação dos CDs"}
        indicador = st.selectbox("Indicador por CD", list(tipos), key="cio_historico_indicador")
        dados = pd.DataFrame(detalhes.get(tipos[indicador], {}), columns=colunas)
        if dados.empty:
            st.info("Sem dados por CD para os filtros e o indicador selecionados.")
        else:
            dados = dados.sort_values(list(reversed(colunas)), ascending=False, na_position="last")
            dados.index = [nomes_cd.get(chave, chave.title()) for chave in dados.index]
            ordem_cd = dados.index.tolist()
            longo = (dados.rename_axis("CD Origem").reset_index()
                     .melt(id_vars="CD Origem", var_name="Mês", value_name="Taxa").dropna(subset=["Taxa"]))
            longo["Percentual"] = longo["Taxa"].map(lambda v: _cio_num(v, 1, "%"))
            grafico = alt.Chart(longo).mark_bar(cornerRadiusEnd=3).encode(
                x=alt.X("Taxa:Q", title=indicador + " (%)", axis=alt.Axis(labelExpr="datum.label + '%'")),
                y=alt.Y("CD Origem:N", sort=ordem_cd, title=None),
                yOffset=alt.YOffset("Mês:N", sort=colunas),
                color=alt.Color("Mês:N", sort=colunas,
                                scale=alt.Scale(domain=colunas, range=["#8aa5ff", "#e4ad55", "#35cda1"])),
                tooltip=["CD Origem:N", "Mês:N", "Percentual:N"],
            ).properties(height=max(115, 58 * len(ordem_cd)))
            st.altair_chart(grafico, use_container_width=True)
            dados = dados.apply(lambda coluna: coluna.map(lambda v: "—" if pd.isna(v) else _cio_num(v, 1, "%")))
            st.dataframe(dados.rename_axis("CD Origem").reset_index(), hide_index=True, use_container_width=True)
    st.caption("As visões demonstrativas do modo mensal não entram neste comparativo.")


def _cio_mensagem_limite_github(ate, sem_dados):
    if ate <= time.time():
        return ""
    mensagem = str(_GitHubLimite(ate))
    if sem_dados:
        fontes = "; ".join(sorted(sem_dados, key=str.casefold))
        return f"**{mensagem}**\n\nSem dados nesta consulta: {fontes}."
    return f"**{mensagem}**\n\nA verificação de algumas fontes foi adiada. Os dados já carregados podem continuar visíveis."


def exibir_visao_geral():
    aviso = {"ate": 0, "sem_dados": set(), "espaco": None}
    token = _CIO_AVISO_GITHUB.set(aviso)
    try:
        _exibir_conteudo_visao_geral(aviso)
    finally:
        _CIO_AVISO_GITHUB.reset(token)
    mensagem = _cio_mensagem_limite_github(aviso["ate"], aviso["sem_dados"])
    if mensagem and aviso["espaco"] is not None:
        titulo, _, detalhe = mensagem.partition("\n\n")
        titulo = html.escape(titulo.removeprefix("**").removesuffix("**"))
        detalhe = html.escape(detalhe)
        aviso["espaco"].markdown(
            '<style>'
            'body:has(.cio-title) [data-testid="stMarkdownContainer"] #cio-aviso-github,'
            'body:has(.cio-title) [data-testid="stMarkdownContainer"] #cio-aviso-github *'
            '{color:#ffffff!important;-webkit-text-fill-color:#ffffff!important;}'
            '</style>'
            '<div id="cio-aviso-github" role="status" style="background:#111111;'
            'border:1px solid #554122;border-left:4px solid #f4b740;border-radius:10px;'
            'padding:14px 18px;line-height:1.55;overflow-wrap:anywhere;">'
            f'<div style="font-weight:700;">{titulo}</div>'
            f'<div style="margin-top:5px;">{detalhe}</div></div>',
            unsafe_allow_html=True,
        )


def _exibir_conteudo_visao_geral(aviso):
    perfis_cd = {
        "Consolidado": {"volume":1280000,"expedicoes":1140000,"custo":12.47,"sla":96.8,"reversa":2.45,"fator":1.00},
        "Campinas": {"volume":238450,"expedicoes":219700,"custo":2.18,"sla":98.2,"reversa":1.88,"fator":0.19},
        "Rio de Janeiro": {"volume":205320,"expedicoes":186400,"custo":2.04,"sla":96.7,"reversa":2.38,"fator":0.16},
        "Brasília": {"volume":141880,"expedicoes":126300,"custo":1.42,"sla":96.1,"reversa":2.42,"fator":0.11},
        "Barueri": {"volume":186750,"expedicoes":169800,"custo":1.81,"sla":97.4,"reversa":2.05,"fator":0.15},
        "Contagem": {"volume":152460,"expedicoes":134900,"custo":1.55,"sla":95.6,"reversa":2.72,"fator":0.12},
        "Palhoça": {"volume":98740,"expedicoes":87900,"custo":1.02,"sla":95.2,"reversa":2.81,"fator":0.08},
        "Jaboatão": {"volume":88760,"expedicoes":77600,"custo":0.94,"sla":94.8,"reversa":2.96,"fator":0.07},
        "Manaus": {"volume":69340,"expedicoes":59400,"custo":0.82,"sla":93.9,"reversa":3.18,"fator":0.05},
        "Salvador": {"volume":98290,"expedicoes":87900,"custo":0.99,"sla":95.0,"reversa":2.89,"fator":0.08},
    }
    empresas = {
        "Consolidado":{"fator":1.00,"score":91.8}, "Claro Móvel":{"fator":0.48,"score":94.6},
        "Claro TV":{"fator":0.18,"score":90.1}, "Embratel":{"fator":0.14,"score":92.7},
        "NET":{"fator":0.12,"score":87.9}, "Claro Fixo":{"fator":0.08,"score":89.4},
    }
    t1, t3, t4 = st.columns([4.2, 1.15, 1.15])
    with t1:
        st.markdown('<div class="cio-title">Central de Inteligência Operacional</div><div class="cio-subtitle">Gerência de Armazenagem, Triagem e Reversa</div>',unsafe_allow_html=True)
    with t3:
        cd_selecionado=st.selectbox("CD Origem",list(perfis_cd.keys()),key="cd_visao_geral")
    with t4:
        empresa_selecionada=st.selectbox("Empresa",list(empresas.keys()),key="empresa_visao_geral")
    aviso["espaco"] = st.empty()

    contexto_cd="Todos os CDs" if cd_selecionado=="Consolidado" else cd_selecionado
    contexto_empresa="Todas as empresas" if empresa_selecionada=="Consolidado" else empresa_selecionada
    contexto=f"{contexto_cd} • {contexto_empresa}"
    periodo = st.radio("Período da Visão Geral", ("Última competência", "Últimos 3 meses"),
                       horizontal=True, key="cio_periodo_visao_geral")
    if periodo == "Últimos 3 meses":
        nomes_cd = {_chave_eas(nome): nome for nome in perfis_cd if nome != "Consolidado"}
        _cio_exibir_historico(cd_selecionado, empresa_selecionada, contexto, nomes_cd)
        return
    erro_sf = ""
    mes_sf, total_pedidos, anterior_sf = None, 0, 0
    sla_d0 = sla_d1 = sla_d2 = meta_sf = None
    diario_sf, rankings_sf = pd.DataFrame(), {}
    try:
        fonte_sf = FONTES_REMOTAS["Separação e Faturamento"]
        base_sf = _carregar_sf(fonte_sf["repositorio"], fonte_sf["branch"], fonte_sf["arquivo"],
                              "configurado" if _github_token() else "publico")
        mes_sf, total_pedidos, anterior_sf, slas_sf, meta_sf, diario_sf, rankings_sf = _resumo_sf(
            base_sf, cd_selecionado, empresa_selecionada)
        sla_d0, sla_d1, sla_d2 = slas_sf
    except Exception:
        erro_sf = "Base de Separação e Faturamento indisponível"
    referencia_sf = mes_sf.strftime("%m/%Y") if mes_sf is not None else ""
    volume_sf = f"{total_pedidos:,}".replace(",", ".") if total_pedidos else "—"
    detalhe_sf = erro_sf or (f"Pedidos processados • {referencia_sf}" if total_pedidos else f"Sem pedidos no recorte • {referencia_sf}")
    variacao_sf, cor_sf = "Sem comparativo mensal", "#c9bdc0"
    if total_pedidos and anterior_sf:
        delta_sf = (total_pedidos / anterior_sf - 1) * 100
        seta_sf = "▲ " if delta_sf > 0 else "▼ " if delta_sf < 0 else ""
        variacao_sf = f"{seta_sf}{delta_sf:+.1f}% vs mês anterior".replace(".", ",")
        cor_sf = "#20c66b" if delta_sf > 0 else "#ff757d" if delta_sf < 0 else cor_sf
    estoque_eas = _card_valores_eas(cd_selecionado, empresa_selecionada)
    resumo_faturas, erro_faturas = {}, ""
    try:
        resumo_faturas = _ler_resumo_faturas(cd_selecionado, empresa_selecionada)
    except Exception:
        erro_faturas = "Fonte de faturas indisponível"
    fatura_total = _card_fatura_total(resumo_faturas, erro_faturas)
    kpis=[
        ("📈", "VALORES DOS EAs", *estoque_eas),
        ("📊", "SEPARAÇÃO E FATURAMENTO", volume_sf, detalhe_sf, variacao_sf, cor_sf),
        ("💲", "CUSTO LOGÍSTICO", *fatura_total),
        ("💰", "RESULTADO DO DRE", *_cio_card_dre(cd_selecionado, empresa_selecionada)),
    ]
    st.markdown(f'<div class="demo-strip">DADOS DA BASE: EAs, FATURAS, SEPARAÇÃO E FATURAMENTO, CANAL VERMELHO, OCUPAÇÃO DOS CDs, NÍVEL DE SERVIÇO DOS OPLs, FORECAST, REVERSA E DRE • DEMAIS VISÕES DEMONSTRATIVAS • {html.escape(contexto)}</div>',unsafe_allow_html=True)
    for col,item in zip(st.columns(4,gap="small"),kpis):
        with col:
            icone,titulo,valor,unidade,variacao,cor=item
            spark = '<div class="cio-spark">⌁╱⌁╱╲╱</div>' if titulo != "RESULTADO DO DRE" else ""
            st.markdown(f'<div class="cio-kpi"><div class="cio-kpi-head"><span class="cio-kpi-icon">{icone}</span><span class="cio-kpi-title">{titulo}</span></div><div class="cio-kpi-value">{valor}</div><div class="cio-kpi-unit">{unidade}</div><div class="cio-kpi-change" style="color:{cor}">{variacao}</div>{spark}</div>',unsafe_allow_html=True)

    nomes_cd_sf = {_chave_eas(nome): nome for nome in perfis_cd if nome != "Consolidado"}
    nomes_empresa_sf = {_chave_eas(nome): nome for nome in empresas if nome != "Consolidado"}
    decisoes = _destaques_sf(rankings_sf, nomes_cd_sf, nomes_empresa_sf, erro_sf)
    for col, (titulo, nome, detalhe, classe) in zip(st.columns(4, gap="small"), decisoes):
        with col:
            st.markdown(f'<div class="decision-card {classe}"><span>{titulo}</span><strong>{html.escape(nome)}</strong><small>{html.escape(detalhe)}</small></div>', unsafe_allow_html=True)

    sla_items = [
        ("SLA ATÉ D+0", _percentual_sf(sla_d0), "Separado e faturado no mesmo dia", "d0"),
        ("SLA ATÉ D+1", _percentual_sf(sla_d1), f"Meta operacional: {_percentual_sf(meta_sf)}", "d1"),
        ("SLA ATÉ D+2", _percentual_sf(sla_d2), "Pedidos concluídos em até dois dias", "d2"),
        ("TOTAL DE PEDIDOS", volume_sf, detalhe_sf, "total"),
    ]
    sla_html = "".join(
        f'<div class="sla-mini {classe}"><span>{titulo}</span><strong>{valor}</strong><small>{descricao}</small></div>'
        for titulo, valor, descricao, classe in sla_items
    )
    st.markdown(f'<div class="sla-summary"><div class="sla-summary-head"><span>📊 SEPARAÇÃO E FATURAMENTO</span><small>{html.escape(contexto)} {html.escape(referencia_sf)}</small></div><div class="sla-summary-grid">{sla_html}</div></div>', unsafe_allow_html=True)

    mes_opl, opl, erro_opl = _cio_ler_live("Nível de Serviços dos OPLs", _cio_resumo_opl, cd_selecionado, empresa_selecionada)
    sla_opl_d2, gap_opl = opl.get("d2"), opl.get("gap")
    opl_items = [
        ("PEDIDOS", _cio_num(opl.get("pedidos")), "Pedidos distintos com lead time válido", "pedidos"),
        ("SLA D+2", _cio_num(sla_opl_d2, 1, "%"), "Conclusão acumulada até D+2", "sla2"),
        ("SLA D+4", _cio_num(opl.get("d4"), 1, "%"), "Conclusão acumulada até D+4", "sla4"),
        ("GAP D+4 → D+2", _cio_num(gap_opl, 1, " p.p."), "Diferença entre os prazos", "gap"),
        ("IMPACTADOS D+3/D+4", _cio_num(opl.get("impacto")), "Registros concluídos entre D+3 e D+4", "impactados"),
        ("LEAD TIME MÉDIO", _cio_num(opl.get("lead"), 2, " dias"), "Tempo médio de conclusão", "lead"),
    ]
    opl_html = "".join(
        f'<div class="opl-mini {classe}"><span>{titulo}</span><strong>{valor}</strong><small>{descricao}</small></div>'
        for titulo, valor, descricao, classe in opl_items
    )
    st.markdown(f'<div class="opl-summary"><div class="opl-summary-head"><span>🚚 NÍVEL DE SERVIÇO DOS OPLs</span><small>{_cio_contexto_live(mes_opl, contexto, erro_opl)}</small></div><div class="opl-summary-grid">{opl_html}</div></div>', unsafe_allow_html=True)

    mes_fcst, fcst, erro_fcst = _cio_ler_live("Forecast e Realizado", _cio_resumo_farol, cd_selecionado, empresa_selecionada)
    desvio_fcst, acuracidade_fcst = fcst.get("desvio"), fcst.get("acuracidade")
    fcst_items = [
        ("REALIZADO", _cio_num(fcst.get("real")), "Volume realizado no período", "realizado"),
        ("FCST ENVIO OPL", _cio_num(fcst.get("opl")), "Previsão de envio aos OPLs", "previsao"),
        ("DESVIO FCST ENVIO OPL", _cio_num(desvio_fcst), "Realizado menos previsão", "desvio"),
        ("ACURACIDADE FCST ENVIO OPL", _cio_num(acuracidade_fcst, 2, "%"), "Aderência do realizado ao forecast", "acuracidade"),
    ]
    fcst_html="".join(f'<div class="sla-mini {classe}"><span>{titulo}</span><strong>{valor}</strong><small>{descricao}</small></div>' for titulo,valor,descricao,classe in fcst_items)
    st.markdown(f'<div class="sla-summary fcst-summary"><div class="sla-summary-head"><span>🔢 FORECAST E REALIZADO</span><small>{_cio_contexto_live(mes_fcst, contexto, erro_fcst)}</small></div><div class="sla-summary-grid">{fcst_html}</div></div>',unsafe_allow_html=True)

    mes_rev, reversa, erro_rev = _cio_ler_live("Recebimento de Usados", _cio_resumo_reversa, cd_selecionado, empresa_selecionada)
    reversa_faixas = []
    for i, rotulo in enumerate(("D+0", "D+1", "D+2", "D+3", "D+4", "ACIMA DE D+4")):
        total_rev = reversa.get("total")
        qtd, acum = reversa["faixas"][i] if total_rev else (None, None)
        percentual = _cio_num(100 * qtd / total_rev if total_rev else None, 1, "%")
        acumulado = _cio_num(100 * acum / total_rev if total_rev else None, 1, "%")
        detalhe = (f"Acumulado até {rotulo}: {acumulado}" if i < 5 else f"{percentual} do total") if total_rev else "Sem dados no recorte"
        reversa_faixas.append((f"SLA {rotulo}", percentual, _cio_num(qtd), detalhe, f"rev{i}"))
    reversa_html = "".join(
        f'<div class="reversa-mini {classe}"><span>{titulo}</span><em>{percentual}</em><strong>{quantidade}</strong><small>{detalhe}</small></div>'
        for titulo, percentual, quantidade, detalhe, classe in reversa_faixas
    )
    st.markdown(f'<div class="reversa-summary"><div class="reversa-summary-head"><span>♻️ RECEBIMENTO DE MATERIAIS • REVERSA MASSIVO</span><small>{_cio_contexto_live(mes_rev, contexto, erro_rev)}</small></div><div class="reversa-summary-grid">{reversa_html}</div></div>', unsafe_allow_html=True)


    _exibir_cards_faturas(resumo_faturas, contexto, erro_faturas)

    erro_cv = ""
    resumo_cv = local_cv = pd.DataFrame()
    referencia_cv = None
    try:
        fonte_cv = FONTES_REMOTAS["Pedidos Canal Vermelho"]
        base_cv, referencia_cv = _carregar_canal_vermelho(
            fonte_cv["repositorio"], fonte_cv["branch"], fonte_cv["arquivo"],
            "configurado" if _github_token() else "publico",
        )
        resumo_cv = _resumir_canal_vermelho(base_cv, referencia_cv, cd_selecionado, empresa_selecionada)
        local_cv = _canal_vermelho_por_localidade(base_cv, referencia_cv, cd_selecionado, empresa_selecionada)
    except Exception:
        erro_cv = "Base de Canal Vermelho indisponível. Consulte Fontes de dados."
    ocupacao, referencia_ocup, erro_ocup = pd.DataFrame(), None, ""
    try:
        ocupacao, referencia_ocup = _ler_ocupacao_cds(cd_selecionado, empresa_selecionada)
    except Exception:
        erro_ocup = "Base de ocupação indisponível. Consulte Fontes de dados."
    local_sf = _sla_d1_por_localidade(base_sf, mes_sf, cd_selecionado, empresa_selecionada) if not erro_sf else pd.DataFrame()
    sf_col, cv_col = st.columns(2, gap="medium")
    with sf_col:
        _exibir_barras_localidade("SEPARAÇÃO E FATURAMENTO D+1 • POR LOCALIDADE", local_sf,
                                  mes_sf, contexto, nomes_cd_sf, erro_sf)
    with cv_col:
        _exibir_barras_localidade("CANAL VERMELHO • POR LOCALIDADE", local_cv,
                                  referencia_cv, contexto, nomes_cd_sf, erro_cv, canal_vermelho=True)
    p1, p2 = st.columns(2, gap="medium")
    with p1:
        _exibir_sla_d2_por_cd(opl.get("por_cd"), mes_opl, contexto, nomes_cd_sf, erro_opl)
    with p2:
        st.markdown('<div class="cio-panel-title">OCUPAÇÃO DOS CDs</div><div class="cio-panel-sub">Faixa recomendada: 75% a 90%</div>', unsafe_allow_html=True)
        if pd.notna(referencia_ocup):
            st.caption(f"Competência: {referencia_ocup.strftime('%m/%Y')} • {contexto}")
        if ocupacao.empty:
            st.info(erro_ocup or "Sem capacidade válida para os filtros selecionados.")
        else:
            limite = max(105, float(ocupacao["Ocupação"].max()) * 1.07)
            ocup_base = alt.Chart(ocupacao).encode(
                x=alt.X("Ocupação:Q", scale=alt.Scale(domain=[0, limite], nice=False),
                        axis=alt.Axis(labelColor="#cbd5df", gridColor="#362329", title=None, labelExpr="datum.label + '%'")),
                y=alt.Y("CD:N", sort="ascending", axis=alt.Axis(labelColor="#f2f4f7", title=None, labelLimit=150)),
                tooltip=["CD:N", alt.Tooltip("Rótulo:N", title="Taxa de ocupação"),
                         "Ocupação Total:Q", "Capacidade Total:Q", "Faixa ocupação:N"],
            )
            ocup_barras = ocup_base.mark_bar(cornerRadiusEnd=5).encode(
                color=alt.Color("Faixa ocupação:N", scale=alt.Scale(domain=["Adequada", "Baixa", "Crítica"],
                                range=["#1dc267", "#f5a623", "#ef3340"]), legend=None),
            )
            ocup_rotulos = ocup_base.transform_filter("datum['Ocupação'] >= 18").mark_text(
                align="right", dx=-8, color="#171015", fontSize=12, fontWeight="bold").encode(text="Rótulo:N")
            ocup_rotulos_curtos = ocup_base.transform_filter("datum['Ocupação'] < 18").mark_text(
                align="left", dx=5, color="#f2f4f7", fontSize=12, fontWeight="bold").encode(text="Rótulo:N")
            ocup_chart = (ocup_barras + ocup_rotulos + ocup_rotulos_curtos).properties(height=max(90, 30 * len(ocupacao))).configure_view(stroke=None).configure(background="#100c0f")
            st.altair_chart(ocup_chart, use_container_width=True)

    # Resumo do indicador Separação e Faturamento no padrão dos dashboards originais.
    st.markdown(f'<div class="cio-panel-title">EVOLUÇÃO DO SLA • D+0, D+1 E D+2</div><div class="cio-panel-sub">Separação e Faturamento • Data NF • {html.escape(referencia_sf)} • Meta D+1: {_percentual_sf(meta_sf)}</div>', unsafe_allow_html=True)
    if diario_sf.empty:
        st.info(erro_sf or "Sem dados diários para o recorte selecionado.")
    else:
        evolucao = diario_sf.melt("Período", value_vars=["Até D+0", "Até D+1", "Até D+2", "Meta"], var_name="Indicador", value_name="SLA")
        chart_evo=alt.Chart(evolucao).mark_line(point=True,strokeWidth=2.4).encode(
            x=alt.X("Período:N",sort=diario_sf["Período"].tolist(),axis=alt.Axis(labelColor="#cbd5df",title=None)),
            y=alt.Y("SLA:Q",scale=alt.Scale(domain=[0,100]),axis=alt.Axis(labelColor="#cbd5df",gridColor="#362329",title="Percentual (%)",titleColor="#cbd5df")),
            color=alt.Color("Indicador:N",scale=alt.Scale(domain=["Até D+0","Até D+1","Até D+2","Meta"],range=["#1479df","#138a2e","#ff3038","#9b9b9b"]),legend=alt.Legend(labelColor="#fff",title=None,orient="right")),
            strokeDash=alt.StrokeDash("Indicador:N",scale=alt.Scale(domain=["Até D+0","Até D+1","Até D+2","Meta"],range=[[1,0],[1,0],[1,0],[7,5]]),legend=None),
            tooltip=["Período","Indicador",alt.Tooltip("SLA:Q",format=".1f")]
        ).properties(height=320).configure_view(stroke=None).configure(background="#100c0f")
        st.altair_chart(chart_evo,use_container_width=True)

    diario_opl = opl.get("diario", pd.DataFrame())
    subtitulo_opl = _cio_contexto_live(mes_opl, contexto, f"SLA por {opl['data_diario']} • Referência D+2: 95%" if not diario_opl.empty else "")
    st.markdown(f'<div class="cio-panel-title">EVOLUÇÃO DO NÍVEL DE SERVIÇO DOS OPLs</div><div class="cio-panel-sub">{subtitulo_opl}</div>', unsafe_allow_html=True)
    if diario_opl.empty:
        st.info(erro_opl or "Sem datas operacionais válidas na competência para o recorte selecionado.")
    else:
        opl_evolucao = diario_opl.assign(**{"Meta D+2": CIO_META_OPL_D2}).melt(
            id_vars=["Período", "Registros"], value_vars=["SLA D+2", "SLA D+4", "Meta D+2"],
            var_name="Indicador", value_name="SLA")
        minimo_opl = float(opl_evolucao["SLA"].min())
        limite_opl = 65 if minimo_opl >= 65 else max(0, int(minimo_opl // 5) * 5 - 5)
        chart_opl=alt.Chart(opl_evolucao).mark_line(point=True,strokeWidth=2.6).encode(
            x=alt.X("Período:N",sort=diario_opl["Período"].tolist(),axis=alt.Axis(labelColor="#cbd5df",title=None)),
            y=alt.Y("SLA:Q",scale=alt.Scale(domain=[limite_opl,100]),axis=alt.Axis(labelColor="#cbd5df",gridColor="#362329",title="Percentual (%)",titleColor="#cbd5df")),
            color=alt.Color("Indicador:N",scale=alt.Scale(domain=["SLA D+2","SLA D+4","Meta D+2"],range=["#f5a623","#1dc267","#9b9b9b"]),legend=alt.Legend(labelColor="#fff",title=None,orient="right")),
            strokeDash=alt.StrokeDash("Indicador:N",scale=alt.Scale(domain=["SLA D+2","SLA D+4","Meta D+2"],range=[[1,0],[1,0],[7,5]]),legend=None),
            tooltip=["Período","Indicador",alt.Tooltip("SLA:Q",format=".1f"), alt.Tooltip("Registros:Q", title="Registros avaliados no dia")]
        ).properties(height=300).configure_view(stroke=None).configure(background="#100c0f")
        st.altair_chart(chart_opl,use_container_width=True)

    st.markdown('<div class="cio-panel-title">RESUMO EXECUTIVO</div><div class="cio-panel-sub">Principais mensagens para decisão no filtro selecionado</div>',unsafe_allow_html=True)
    resumo_cards=[
        _resumo_variacao_faturas(resumo_faturas, erro_faturas),
        ("Separação e Faturamento", f"D+1 em {_percentual_sf(sla_d1)}" if sla_d1 is not None else "Sem resultado disponível", detalhe_sf, ("good" if sla_d1 >= meta_sf else "bad") if sla_d1 is not None else ""),
        ("Nível de Serviço OPLs", f"D+2 em {_cio_num(sla_opl_d2, 1, '%')}" if opl else "Sem resultado disponível",
         f"Gap para D+4 de {_cio_num(gap_opl, 1, ' p.p.')}" if opl else erro_opl,
         ("good" if sla_opl_d2 >= CIO_META_OPL_D2 else "bad") if opl else ""),
        _resumo_executivo_canal_vermelho(resumo_cv, erro_cv),
        _resumo_executivo_ocupacao(ocupacao, referencia_ocup, erro_ocup),
        ("Forecast", f"Acuracidade de {_cio_num(acuracidade_fcst, 2, '%')}" if acuracidade_fcst is not None else "Sem acuracidade disponível",
         f"Desvio de {_cio_num(desvio_fcst)}" if fcst else erro_fcst,
         ("good" if acuracidade_fcst >= 98 else "bad") if acuracidade_fcst is not None else ""),
    ]
    cols=st.columns(3,gap="small")
    for i,(titulo,valor,detalhe,classe) in enumerate(resumo_cards):
        with cols[i%3]:
            st.markdown(f'<div class="executive-summary {classe}"><span>{titulo}</span><strong>{valor}</strong><small>{detalhe}</small></div>',unsafe_allow_html=True)




def exibir_atualizacoes():
    st.markdown('<div class="overview-title">Atualizações dos indicadores</div>',unsafe_allow_html=True)
    st.caption("Periodicidade, referência dos dados e disponibilidade dos painéis.")
    df=pd.DataFrame(catalogo_visao_geral()); area=st.selectbox("Área",["Todas"]+list(INDICADORES.keys()),key="filtro_area_atualizacoes")
    if area!="Todas": df=df[df["Área"]==area]
    st.dataframe(df,use_container_width=True,hide_index=True)


def exibir_minha_conta():
    u=st.session_state.usuario_logado or {}
    st.markdown('<div class="overview-title">Minha conta</div>',unsafe_allow_html=True)
    with st.container(border=True):
        c1,c2=st.columns(2)
        with c1: st.write(f"**Nome:** {u.get('nome_completo') or 'Não informado'}"); st.write(f"**Usuário:** {u.get('usuario') or 'Não informado'}"); st.write(f"**E-mail:** {u.get('email') or 'Não informado'}")
        with c2: st.write(f"**Perfil:** {u.get('perfil') or 'USUARIO'}"); st.write(f"**Aprovado em:** {data_hora_brasilia(u.get('aprovado_em'))}"); st.write("**Status:** Ativo")


def exibir_portal_usuario():
    u=st.session_state.usuario_logado or {}; nome=u.get("nome_completo") or u.get("usuario") or "Usuário"
    with st.sidebar:
        st.markdown('<div class="side-brand">Central Operacional</div>',unsafe_allow_html=True); st.caption(f"Acesso de {nome}")
        pagina=st.radio("Navegação",["🏠 Visão Geral","📊 Indicadores","🗄️ Fontes de dados","📅 Atualizações","👤 Minha conta"],label_visibility="collapsed",key="pagina_portal_usuario")
        st.divider()
        if st.button("Sair",use_container_width=True,key="sair_menu_lateral"):
            st.session_state.usuario_logado=None; st.session_state.pop("pagina_portal_usuario",None); st.rerun()
    if pagina=="🏠 Visão Geral": exibir_visao_geral()
    elif pagina=="📊 Indicadores": exibir_central_indicadores()
    elif pagina=="🗄️ Fontes de dados": exibir_fontes_dados()
    elif pagina=="📅 Atualizações": exibir_atualizacoes()
    else: exibir_minha_conta()


def exibir_central_indicadores():
    usuario_atual = st.session_state.usuario_logado or {}
    st.markdown('<div class="overview-title">Indicadores operacionais</div>', unsafe_allow_html=True)
    st.caption("Selecione a área e clique no card para abrir o painel detalhado.")
    area = st.segmented_control("Área operacional", list(INDICADORES.keys()), default="Armazenagem", key="area_indicadores_padrao", label_visibility="collapsed") or "Armazenagem"
    indicadores = INDICADORES.get(area, [])

    if not indicadores:
        st.info(f"Nenhum indicador disponível para a área de {area} no momento.")
        return

    for inicio in range(0, len(indicadores), 5):
        linha = indicadores[inicio:inicio + 5]
        colunas = st.columns(5, gap="medium")
        for coluna, indicador in zip(colunas, linha):
            with coluna:
                destino = gerar_url_canal_vermelho() if indicador["url"] == "CANAL_VERMELHO" else indicador["url"]
                titulo = indicador["titulo"]
                icone = indicador["icone"]
                periodicidade = indicador.get("periodicidade") or "A definir"
                ultima_atualizacao = indicador.get("ultima_atualizacao") or "-"
                rodape_atualizacao = f"{periodicidade} • Atualizado até {ultima_atualizacao}"
                st.markdown(
                    f"""<div class="card-indicador-visual">
                        <div class="card-indicador-principal">
                            <span class="card-indicador-icone">{html.escape(str(icone))}</span>
                            <span class="card-indicador-titulo">{html.escape(str(titulo))}</span>
                        </div>
                        <div class="card-indicador-rodape">{html.escape(rodape_atualizacao)}</div>
                    </div>""",
                    unsafe_allow_html=True,
                )
                if st.button(
                    f"Abrir {titulo}",
                    key=f"card_indicador_{area}_{inicio}_{titulo}",
                    use_container_width=True,
                    type="secondary",
                ):
                    registrar_acesso_indicador(usuario_atual, area, titulo, destino)
                    st.session_state.indicador_destino_pendente = destino
                    st.rerun()

    destino_pendente = st.session_state.pop("indicador_destino_pendente", None)
    if destino_pendente:
        destino_js = json.dumps(destino_pendente)
        components_html(
            f"<script>window.parent.open({destino_js}, '_blank', 'noopener,noreferrer');</script>",
            height=0,
        )


def iniciar_banco():
    with conectar() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_completo TEXT,
            usuario TEXT,
            email TEXT,
            nome_hash TEXT UNIQUE NOT NULL,
            email_hash TEXT UNIQUE NOT NULL,
            senha_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            iteracoes INTEGER NOT NULL DEFAULT 600000,
            codigo_dispositivo_hash TEXT,
            ativo INTEGER NOT NULL DEFAULT 0,
            perfil TEXT NOT NULL DEFAULT 'USUARIO',
            criado_em TEXT NOT NULL,
            aprovado_em TEXT,
            atualizado_em TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS solicitacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT NOT NULL,
            usuario_id INTEGER,
            nome_completo TEXT,
            usuario TEXT NOT NULL,
            email TEXT NOT NULL,
            nome_hash TEXT NOT NULL,
            email_hash TEXT NOT NULL,
            senha_hash_pendente TEXT NOT NULL,
            salt_pendente TEXT NOT NULL,
            iteracoes INTEGER NOT NULL DEFAULT 600000,
            codigo_dispositivo_hash TEXT,
            status TEXT NOT NULL DEFAULT 'PENDENTE',
            criado_em TEXT NOT NULL,
            decidido_em TEXT,
            decidido_por TEXT,
            observacao TEXT,
            FOREIGN KEY(usuario_id) REFERENCES usuarios(id)
        );
        CREATE TABLE IF NOT EXISTS auditoria (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            acao TEXT NOT NULL,
            referencia TEXT,
            administrador TEXT,
            criado_em TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS acessos_indicadores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER,
            nome_completo TEXT,
            usuario TEXT,
            area TEXT NOT NULL,
            indicador TEXT NOT NULL,
            url TEXT NOT NULL,
            acessado_em TEXT NOT NULL,
            sessao_id TEXT,
            FOREIGN KEY(usuario_id) REFERENCES usuarios(id)
        );
        CREATE INDEX IF NOT EXISTS idx_acessos_indicadores_data
            ON acessos_indicadores(acessado_em);
        CREATE INDEX IF NOT EXISTS idx_acessos_indicadores_usuario
            ON acessos_indicadores(usuario_id);
        """)


def importar_json_legado():
    if not USUARIOS_JSON.exists():
        return
    try:
        dados = json.loads(USUARIOS_JSON.read_text(encoding="utf-8"))
    except Exception:
        return
    with conectar() as con:
        quantidade = con.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
        if quantidade:
            return
        for u in dados.get("usuarios", []):
            con.execute("""INSERT OR IGNORE INTO usuarios
                (nome_hash,email_hash,senha_hash,salt,iteracoes,codigo_dispositivo_hash,ativo,perfil,criado_em,aprovado_em,atualizado_em)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (
                u["nome_hash"], u["email_hash"], u["senha_hash"], u["salt"], u.get("iteracoes", ITERACOES),
                u.get("codigo_dispositivo_hash"), 1 if u.get("ativo") else 0, "USUARIO",
                u.get("aprovado_em") or agora_iso(), u.get("aprovado_em"), agora_iso()
            ))


def criar_solicitacao_cadastro(nome, usuario, email, senha):
    usuario = normalizar_usuario(usuario)
    email = normalizar_email(email)
    if not usuario or not email.endswith("@claro.com.br") or len(senha) < 8:
        raise ValueError("Revise o usuário, o e-mail corporativo e a senha.")
    nome_hash, email_hash = sha256(usuario.lower()), sha256(email)
    senha_hash, salt = gerar_hash_senha(senha)
    with conectar() as con:
        existe = con.execute("SELECT 1 FROM usuarios WHERE nome_hash=? OR email_hash=?", (nome_hash, email_hash)).fetchone()
        pendente = con.execute("SELECT 1 FROM solicitacoes WHERE status='PENDENTE' AND (nome_hash=? OR email_hash=?)", (nome_hash, email_hash)).fetchone()
        if existe or pendente:
            raise ValueError("Já existe cadastro ou solicitação pendente para os dados informados.")
        con.execute("""INSERT INTO solicitacoes
            (tipo,nome_completo,usuario,email,nome_hash,email_hash,senha_hash_pendente,salt_pendente,iteracoes,codigo_dispositivo_hash,status,criado_em)
            VALUES('CADASTRO',?,?,?,?,?,?,?,?,?,'PENDENTE',?)""",
            (nome.strip(), usuario, email, nome_hash, email_hash, senha_hash, salt, ITERACOES, None, agora_iso()))
    return True


def criar_solicitacao_senha(usuario, email, nova_senha):
    usuario = normalizar_usuario(usuario)
    email = normalizar_email(email)
    if len(nova_senha) < 8:
        raise ValueError("A nova senha deve ter no mínimo 8 caracteres.")
    nome_hash, email_hash = sha256(usuario.lower()), sha256(email)
    with conectar() as con:
        u = con.execute("SELECT * FROM usuarios WHERE nome_hash=? AND email_hash=? AND ativo=1", (nome_hash, email_hash)).fetchone()
        # Mensagem externa deve continuar genérica; ausência não revela cadastro.
        if not u:
            return
        pendente = con.execute("SELECT 1 FROM solicitacoes WHERE status='PENDENTE' AND tipo='REDEFINICAO_SENHA' AND usuario_id=?", (u["id"],)).fetchone()
        if pendente:
            return
        senha_hash, salt = gerar_hash_senha(nova_senha)
        con.execute("""INSERT INTO solicitacoes
            (tipo,usuario_id,nome_completo,usuario,email,nome_hash,email_hash,senha_hash_pendente,salt_pendente,iteracoes,status,criado_em)
            VALUES('REDEFINICAO_SENHA',?,?,?,?,?,?,?,?,?,'PENDENTE',?)""",
            (u["id"], u["nome_completo"], usuario, email, nome_hash, email_hash, senha_hash, salt, ITERACOES, agora_iso()))


def autenticar_usuario(usuario, email, senha):
    nome_hash = sha256(normalizar_usuario(usuario).lower())
    email_hash = sha256(normalizar_email(email))
    with conectar() as con:
        u = con.execute("SELECT * FROM usuarios WHERE nome_hash=? AND email_hash=? AND ativo=1", (nome_hash, email_hash)).fetchone()
    if not u or not conferir_senha(senha, u["salt"], u["senha_hash"], u["iteracoes"]):
        return None
    return dict(u)


def credenciais_admin_validas(usuario, senha):
    admin_user = st.secrets.get("ADMIN_USUARIO", "")
    admin_hash = st.secrets.get("ADMIN_SENHA_HASH", "")
    return bool(admin_user and admin_hash and hmac.compare_digest(usuario, admin_user) and hmac.compare_digest(sha256(senha), admin_hash))


def gerar_url_email_status_solicitacao(solicitacao, aprovado, observacao=""):
    nome = solicitacao.get("nome_completo") or solicitacao.get("usuario") or "Usuário"
    destinatario = solicitacao.get("email") or ""
    tipo = solicitacao.get("tipo")
    observacao = str(observacao or "").strip()

    if tipo == "CADASTRO" and aprovado:
        assunto = "Central de Inteligência Operacional | Cadastro aprovado"
        corpo = f"""Olá, {nome}.

Informamos que sua solicitação de acesso à Central de Inteligência Operacional foi aprovada.

Dados do cadastro:
Usuário: {solicitacao.get('usuario') or '-'}
E-mail: {destinatario}
Status: Aprovado

Você já pode acessar a Central utilizando seu usuário, e-mail corporativo e a senha cadastrada.

Em caso de dificuldade no acesso, entre em contato com a equipe responsável.

Central de Inteligência Operacional"""
    elif tipo == "CADASTRO":
        assunto = "Central de Inteligência Operacional | Solicitação de cadastro"
        corpo = f"""Olá, {nome}.

Informamos que sua solicitação de acesso à Central de Inteligência Operacional não foi aprovada neste momento.

Status da solicitação: Reprovada
Observação: {observacao or 'Não informada'}

Caso necessite de esclarecimentos ou de uma nova análise, entre em contato com a equipe responsável.

Central de Inteligência Operacional"""
    elif aprovado:
        assunto = "Central de Inteligência Operacional | Redefinição de senha aprovada"
        corpo = f"""Olá, {nome}.

Sua solicitação de redefinição de senha da Central de Inteligência Operacional foi aprovada.

A nova senha cadastrada na solicitação já está ativa e poderá ser utilizada no próximo acesso.

Por segurança, nunca compartilhe sua senha com outras pessoas.

Central de Inteligência Operacional"""
    else:
        assunto = "Central de Inteligência Operacional | Solicitação de redefinição de senha"
        corpo = f"""Olá, {nome}.

Informamos que sua solicitação de redefinição de senha não foi aprovada neste momento.

Status da solicitação: Reprovada
Observação: {observacao or 'Não informada'}

Caso não reconheça essa solicitação ou precise de uma nova análise, entre em contato com a equipe responsável.

Central de Inteligência Operacional"""

    return (
        "https://outlook.office.com/mail/deeplink/compose"
        f"?to={quote(destinatario)}&subject={quote(assunto)}&body={quote(corpo)}"
    )


def decidir_solicitacao(solicitacao_id, aprovar, administrador, observacao=""):
    with conectar() as con:
        s = con.execute("SELECT * FROM solicitacoes WHERE id=? AND status='PENDENTE'", (solicitacao_id,)).fetchone()
        if not s:
            return
        status = "APROVADO" if aprovar else "REJEITADO"
        if aprovar and s["tipo"] == "CADASTRO":
            con.execute("""INSERT INTO usuarios
                (nome_completo,usuario,email,nome_hash,email_hash,senha_hash,salt,iteracoes,codigo_dispositivo_hash,ativo,perfil,criado_em,aprovado_em,atualizado_em)
                VALUES(?,?,?,?,?,?,?,?,?,1,'USUARIO',?,?,?)""",
                (s["nome_completo"],s["usuario"],s["email"],s["nome_hash"],s["email_hash"],s["senha_hash_pendente"],s["salt_pendente"],s["iteracoes"],s["codigo_dispositivo_hash"],s["criado_em"],agora_iso(),agora_iso()))
        elif aprovar and s["tipo"] == "REDEFINICAO_SENHA":
            con.execute("UPDATE usuarios SET senha_hash=?,salt=?,iteracoes=?,atualizado_em=? WHERE id=?",
                        (s["senha_hash_pendente"],s["salt_pendente"],s["iteracoes"],agora_iso(),s["usuario_id"]))
        con.execute("UPDATE solicitacoes SET status=?,decidido_em=?,decidido_por=?,observacao=? WHERE id=?",
                    (status,agora_iso(),administrador,observacao,solicitacao_id))
        con.execute("INSERT INTO auditoria(acao,referencia,administrador,criado_em) VALUES(?,?,?,?)",
                    (f"{status}_{s['tipo']}",str(solicitacao_id),administrador,agora_iso()))


def listar_usuarios():
    with conectar() as con:
        return [dict(x) for x in con.execute(
            """SELECT id,nome_completo,usuario,email,ativo,perfil,criado_em,aprovado_em,atualizado_em
               FROM usuarios ORDER BY COALESCE(nome_completo,usuario,email,nome_hash)"""
        ).fetchall()]


def gerar_relacao_usuarios_xlsx(usuarios):
    colunas = [
        "Nome",
        "Usuário",
        "E-mail",
        "Perfil",
        "Status atual",
        "Criado em",
        "Aprovado em",
        "Atualizado em",
    ]

    wb = Workbook()
    ws = wb.active
    ws.title = "Usuarios"
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = "A2"

    preenchimento_cabecalho = PatternFill("solid", fgColor="C00000")
    fonte_cabecalho = Font(color="FFFFFF", bold=True, size=11)
    borda_inferior = Border(bottom=Side(style="thin", color="D9D9D9"))

    for coluna, titulo in enumerate(colunas, start=1):
        celula = ws.cell(row=1, column=coluna, value=titulo)
        celula.fill = preenchimento_cabecalho
        celula.font = fonte_cabecalho
        celula.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 32

    for linha, item in enumerate(usuarios, start=2):
        status_atual = "Ativo" if item.get("ativo") else "Desativado"
        valores = [
            item.get("nome_completo") or "Cadastro legado",
            str(item.get("usuario") or "Não disponível"),
            item.get("email") or "Não disponível",
            str(item.get("perfil") or "USUARIO").upper(),
            status_atual,
            data_hora_brasilia(item.get("criado_em")) if item.get("criado_em") else "-",
            data_hora_brasilia(item.get("aprovado_em")) if item.get("aprovado_em") else "-",
            data_hora_brasilia(item.get("atualizado_em")) if item.get("atualizado_em") else "-",
        ]
        for coluna, valor in enumerate(valores, start=1):
            celula = ws.cell(row=linha, column=coluna, value=valor)
            celula.alignment = Alignment(vertical="center", wrap_text=True)
            celula.border = borda_inferior
            if coluna in (2, 3):
                celula.number_format = "@"
        ws.row_dimensions[linha].height = 28

    larguras = {
        "A": 35,
        "B": 24,
        "C": 36,
        "D": 18,
        "E": 18,
        "F": 24,
        "G": 24,
        "H": 24,
    }
    for coluna, largura in larguras.items():
        ws.column_dimensions[coluna].width = largura

    ws.auto_filter.ref = f"A1:H{max(ws.max_row, 1)}"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:1"

    arquivo = BytesIO()
    wb.save(arquivo)
    arquivo.seek(0)
    return arquivo.getvalue()


def editar_cadastro_usuario(usuario_id, nome_completo, usuario, email, administrador):
    nome_completo = str(nome_completo or "").strip()
    usuario = normalizar_usuario(usuario)
    email = normalizar_email(email)
    if not nome_completo:
        raise ValueError("Informe o nome completo.")
    if not usuario:
        raise ValueError("Informe um nome de usuário válido.")
    if not email.endswith("@claro.com.br"):
        raise ValueError("Informe um e-mail corporativo válido.")

    novo_nome_hash = sha256(usuario.lower())
    novo_email_hash = sha256(email)
    with conectar() as con:
        atual = con.execute(
            "SELECT id,nome_completo,usuario,email,nome_hash,email_hash FROM usuarios WHERE id=?",
            (usuario_id,),
        ).fetchone()
        if not atual:
            raise ValueError("Cadastro não localizado.")

        duplicado = con.execute(
            """SELECT id FROM usuarios
               WHERE id<>? AND (nome_hash=? OR email_hash=?)""",
            (usuario_id, novo_nome_hash, novo_email_hash),
        ).fetchone()
        if duplicado:
            raise ValueError("O usuário ou o e-mail informado já pertence a outro cadastro.")

        referencia = json.dumps({
            "usuario_id": usuario_id,
            "nome_anterior": atual["nome_completo"],
            "usuario_anterior": atual["usuario"],
            "email_anterior": atual["email"],
            "nome_novo": nome_completo,
            "usuario_novo": usuario,
            "email_novo": email,
        }, ensure_ascii=False)
        con.execute(
            """UPDATE usuarios
               SET nome_completo=?,usuario=?,email=?,nome_hash=?,email_hash=?,atualizado_em=?
               WHERE id=?""",
            (nome_completo, usuario, email, novo_nome_hash, novo_email_hash, agora_iso(), usuario_id),
        )
        con.execute(
            "INSERT INTO auditoria(acao,referencia,administrador,criado_em) VALUES(?,?,?,?)",
            ("EDITAR_CADASTRO_USUARIO", referencia, administrador, agora_iso()),
        )
    return True


def alterar_status_usuario(usuario_id, ativo, administrador):
    with conectar() as con:
        usuario = con.execute("SELECT id,usuario,email,ativo FROM usuarios WHERE id=?", (usuario_id,)).fetchone()
        if not usuario:
            return False
        con.execute("UPDATE usuarios SET ativo=?,atualizado_em=? WHERE id=?", (1 if ativo else 0, agora_iso(), usuario_id))
        con.execute("INSERT INTO auditoria(acao,referencia,administrador,criado_em) VALUES(?,?,?,?)",
                    ("REATIVAR_USUARIO" if ativo else "DESATIVAR_USUARIO", str(usuario_id), administrador, agora_iso()))
    return True


def excluir_usuario(usuario_id, administrador):
    with conectar() as con:
        usuario = con.execute("SELECT id FROM usuarios WHERE id=?", (usuario_id,)).fetchone()
        if not usuario:
            return False
        # Preserva o histórico das solicitações, removendo apenas o vínculo técnico.
        con.execute("UPDATE solicitacoes SET usuario_id=NULL WHERE usuario_id=?", (usuario_id,))
        con.execute("DELETE FROM usuarios WHERE id=?", (usuario_id,))
        con.execute("INSERT INTO auditoria(acao,referencia,administrador,criado_em) VALUES(?,?,?,?)",
                    ("EXCLUIR_USUARIO", str(usuario_id), administrador, agora_iso()))
    return True


def importar_usuarios_json_manual(arquivo, administrador):
    try:
        dados = json.loads(arquivo.getvalue().decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("O arquivo selecionado não contém um JSON válido.") from exc

    usuarios = dados.get("usuarios") if isinstance(dados, dict) else None
    if not isinstance(usuarios, list):
        raise ValueError("O JSON precisa conter a chave 'usuarios' no formato de lista.")

    obrigatorios = {"nome_hash", "email_hash", "senha_hash", "salt"}
    analisados = len(usuarios)
    incluidos = atualizados = ignorados = 0
    erros = []

    with conectar() as con:
        for indice, item in enumerate(usuarios, start=1):
            if not isinstance(item, dict):
                ignorados += 1
                erros.append(f"Registro {indice}: estrutura inválida.")
                continue

            ausentes = sorted(campo for campo in obrigatorios if not item.get(campo))
            if ausentes:
                ignorados += 1
                erros.append(f"Registro {indice}: campos ausentes: {', '.join(ausentes)}.")
                continue

            try:
                iteracoes = int(item.get("iteracoes", ITERACOES))
                bytes.fromhex(str(item["salt"]))
            except (TypeError, ValueError):
                ignorados += 1
                erros.append(f"Registro {indice}: salt ou iterações inválidos.")
                continue

            existente = con.execute(
                """SELECT id,nome_completo,usuario,email,perfil,criado_em,aprovado_em,
                          atualizado_em,codigo_dispositivo_hash
                   FROM usuarios WHERE nome_hash=? OR email_hash=?""",
                (item["nome_hash"], item["email_hash"]),
            ).fetchone()

            agora = agora_iso()
            criado_em = item.get("criado_em") or (existente["criado_em"] if existente else None) or item.get("aprovado_em") or agora
            aprovado_em = item.get("aprovado_em") or (existente["aprovado_em"] if existente else None)
            atualizado_em = item.get("atualizado_em") or agora
            perfil = str(item.get("perfil") or (existente["perfil"] if existente else None) or "USUARIO")
            ativo = 1 if item.get("ativo", True) else 0
            valores = (
                item.get("nome_completo") or (existente["nome_completo"] if existente else None),
                item.get("usuario") or (existente["usuario"] if existente else None),
                item.get("email") or (existente["email"] if existente else None),
                item["nome_hash"],
                item["email_hash"],
                item["senha_hash"],
                item["salt"],
                iteracoes,
                item.get("codigo_dispositivo_hash") or (existente["codigo_dispositivo_hash"] if existente else None),
                ativo,
                perfil,
                criado_em,
                aprovado_em,
                atualizado_em,
            )

            if existente:
                con.execute(
                    """UPDATE usuarios SET
                       nome_completo=?,usuario=?,email=?,nome_hash=?,email_hash=?,senha_hash=?,salt=?,iteracoes=?,
                       codigo_dispositivo_hash=?,ativo=?,perfil=?,criado_em=?,aprovado_em=?,atualizado_em=?
                       WHERE id=?""",
                    valores + (existente["id"],),
                )
                atualizados += 1
            else:
                con.execute(
                    """INSERT INTO usuarios
                       (nome_completo,usuario,email,nome_hash,email_hash,senha_hash,salt,iteracoes,
                        codigo_dispositivo_hash,ativo,perfil,criado_em,aprovado_em,atualizado_em)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    valores,
                )
                incluidos += 1

        acessos_backup = dados.get("acessos_indicadores", []) if isinstance(dados, dict) else []
        if isinstance(acessos_backup, list):
            for acesso in acessos_backup:
                if not isinstance(acesso, dict) or not acesso.get("indicador") or not acesso.get("acessado_em"):
                    continue
                duplicado_acesso = con.execute(
                    """SELECT 1 FROM acessos_indicadores
                       WHERE COALESCE(usuario_id,-1)=COALESCE(?,-1) AND indicador=? AND acessado_em=? AND COALESCE(sessao_id,'')=COALESCE(?,'')""",
                    (acesso.get("usuario_id"), acesso.get("indicador"), acesso.get("acessado_em"), acesso.get("sessao_id")),
                ).fetchone()
                if not duplicado_acesso:
                    con.execute(
                        """INSERT INTO acessos_indicadores
                           (usuario_id,nome_completo,usuario,area,indicador,url,acessado_em,sessao_id)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (
                            acesso.get("usuario_id"), acesso.get("nome_completo"), acesso.get("usuario"),
                            acesso.get("area") or "Não informada", acesso.get("indicador"), acesso.get("url") or "",
                            acesso.get("acessado_em"), acesso.get("sessao_id"),
                        ),
                    )

        con.execute(
            "INSERT INTO auditoria(acao,referencia,administrador,criado_em) VALUES(?,?,?,?)",
            (
                "RESTAURAR_BACKUP_USUARIOS_JSON",
                f"analisados={analisados};incluidos={incluidos};atualizados={atualizados};ignorados={ignorados}",
                administrador,
                agora_iso(),
            ),
        )

    return {
        "analisados": analisados,
        "incluidos": incluidos,
        "atualizados": atualizados,
        "ignorados": ignorados,
        "erros": erros,
    }


def complementar_cadastros_xlsx(arquivo, administrador):
    try:
        planilha = pd.read_excel(arquivo, sheet_name="Usuarios", engine="openpyxl", dtype=str)
    except ValueError as exc:
        raise ValueError("A planilha precisa conter uma guia chamada 'Usuarios'.") from exc
    except Exception as exc:
        raise ValueError("Não foi possível ler o arquivo XLSX selecionado.") from exc

    planilha.columns = [str(coluna).strip().lower() for coluna in planilha.columns]
    obrigatorias = ["nome_completo", "usuario", "email"]
    ausentes = [coluna for coluna in obrigatorias if coluna not in planilha.columns]
    if ausentes:
        raise ValueError("Colunas obrigatórias ausentes: " + ", ".join(ausentes) + ".")

    planilha = planilha[obrigatorias].fillna("")
    analisados = len(planilha)
    complementados = ja_completos = nao_localizados = ignorados = 0
    erros = []
    with conectar() as con:
        for numero_linha, linha in enumerate(planilha.itertuples(index=False), start=2):
            nome_completo = str(linha.nome_completo).strip()
            usuario = normalizar_usuario(str(linha.usuario))
            email = normalizar_email(str(linha.email))
            if not nome_completo or not usuario or not email:
                ignorados += 1
                erros.append(f"Linha {numero_linha}: nome, usuário ou e-mail não preenchido.")
                continue
            if not email.endswith("@claro.com.br"):
                ignorados += 1
                erros.append(f"Linha {numero_linha}: e-mail corporativo inválido.")
                continue
            cadastro = con.execute(
                "SELECT id,nome_completo,usuario,email FROM usuarios WHERE nome_hash=? AND email_hash=?",
                (sha256(usuario.lower()), sha256(email)),
            ).fetchone()
            if not cadastro:
                nao_localizados += 1
                erros.append(f"Linha {numero_linha}: cadastro legado não localizado pelos dados informados.")
                continue
            valores_atuais = (
                str(cadastro["nome_completo"] or ""),
                str(cadastro["usuario"] or ""),
                str(cadastro["email"] or ""),
            )
            valores_planilha = (nome_completo, usuario, email)
            if valores_atuais == valores_planilha:
                ja_completos += 1
                continue

            con.execute(
                "UPDATE usuarios SET nome_completo=?,usuario=?,email=?,atualizado_em=? WHERE id=?",
                (nome_completo, usuario, email, agora_iso(), cadastro["id"]),
            )
            complementados += 1
        con.execute(
            "INSERT INTO auditoria(acao,referencia,administrador,criado_em) VALUES(?,?,?,?)",
            ("COMPLEMENTAR_CADASTROS_XLSX",
             f"analisados={analisados};complementados={complementados};ja_completos={ja_completos};nao_localizados={nao_localizados};ignorados={ignorados}",
             administrador, agora_iso()),
        )
    return {"analisados": analisados, "complementados": complementados,
            "ja_completos": ja_completos, "nao_localizados": nao_localizados,
            "ignorados": ignorados, "erros": erros}


def exportar_backup_completo_usuarios():
    campos = (
        "nome_completo,usuario,email,nome_hash,email_hash,senha_hash,salt,iteracoes,"
        "codigo_dispositivo_hash,ativo,perfil,criado_em,aprovado_em,atualizado_em"
    )
    with conectar() as con:
        linhas = con.execute(
            f"SELECT {campos} FROM usuarios ORDER BY id"
        ).fetchall()
    return json.dumps(
        {
            "tipo": "BACKUP_COMPLETO_USUARIOS_CENTRAL",
            "versao": 29,
            "usuarios": [dict(linha) for linha in linhas],
            "acessos_indicadores": [dict(linha) for linha in conectar().execute(
                "SELECT usuario_id,nome_completo,usuario,area,indicador,url,acessado_em,sessao_id FROM acessos_indicadores ORDER BY id"
            ).fetchall()],
            "atualizado_em": agora_iso(),
        },
        ensure_ascii=False,
        indent=2,
    )


iniciar_banco()
importar_json_legado()

st.markdown("""
<style>
.stApp{background:#eef0f3}
.block-container{max-width:1900px;padding-top:2.35rem;padding-left:1.25rem;padding-right:1.25rem}
.portal-head{position:relative;border-radius:0 0 24px 24px;overflow:hidden;background:linear-gradient(180deg,#b51f25 0%,#cf2b25 48%,#f47b45 100%);box-shadow:0 12px 30px rgba(103,0,0,.17);padding:30px 26px 18px;margin:-1.35rem -1.25rem 1.25rem;color:#fff}
.portal-head:after{content:"";position:absolute;width:420px;height:220px;right:-130px;top:-120px;border-radius:50%;background:radial-gradient(circle,rgba(255,255,255,.14),transparent 68%)}
.portal-brand{position:relative;z-index:1;display:flex;align-items:center;justify-content:center;gap:20px;min-height:82px}
.portal-logo-claro{width:88px;height:88px;object-fit:contain;flex:0 0 auto}
.portal-logo-logistica{width:145px;height:70px;object-fit:contain;flex:0 0 auto}
.portal-sep{width:1px;height:56px;background:rgba(255,255,255,.58);flex:0 0 1px}
.portal-title{font-size:30px;font-weight:850;line-height:1.12;letter-spacing:-.6px;text-align:center;white-space:nowrap}
.portal-subtitle{position:relative;z-index:1;text-align:center;margin-top:2px;color:rgba(255,255,255,.86);font-size:13px;font-weight:600}
.welcome-strip{padding:15px 18px;border-radius:16px;background:linear-gradient(90deg,#fff,#fff7f4);border:1px solid rgba(218,41,28,.14);box-shadow:0 8px 22px rgba(70,20,20,.08);color:#333;font-size:1rem;font-weight:750}
.pendencia{padding:.8rem 1rem;border-radius:12px;background:#fff3cd;border:1px solid #ffec99;color:#7a5200;font-weight:700}
/* Modelo 1: cards modernos com ícones */
.indicador-card-link{position:relative;display:flex;min-height:182px;padding:26px 18px 22px;border:1px solid rgba(218,41,28,.14);border-radius:22px;overflow:hidden;background:linear-gradient(145deg,rgba(255,255,255,.99),rgba(255,246,243,.97));box-shadow:0 10px 28px rgba(79,20,20,.10);text-decoration:none!important;color:#292929!important;flex-direction:column;align-items:center;justify-content:center;transition:transform .22s ease,box-shadow .22s ease,border-color .22s ease}
.indicador-card-link:before{content:"";position:absolute;width:140px;height:140px;right:-66px;top:-66px;border-radius:50%;background:radial-gradient(circle,rgba(244,123,69,.27),rgba(218,41,28,.07) 55%,transparent 71%)}
.indicador-card-link:hover{transform:translateY(-6px);box-shadow:0 18px 38px rgba(122,25,25,.18);border-color:rgba(218,41,28,.36)}
.indicador-card-acento{position:absolute;left:0;top:0;width:100%;height:5px;background:linear-gradient(90deg,#b51f25,#da291c 50%,#f47b45)}
.indicador-card-simbolo{display:flex;align-items:center;justify-content:center;width:64px;height:64px;border-radius:20px;background:linear-gradient(145deg,#ed3025,#b51f25);color:#fff;font-size:30px;line-height:1;box-shadow:0 9px 20px rgba(181,31,37,.25);z-index:1;transition:transform .22s ease}
.indicador-card-link:hover .indicador-card-simbolo{transform:scale(1.06)}
.indicador-card-titulo{display:flex;align-items:center;justify-content:center;text-align:center;min-height:54px;margin:16px 0 0;font-size:1rem;font-weight:850;line-height:1.25;z-index:1}
@media(max-width:900px){.portal-brand{gap:12px;flex-wrap:wrap}.portal-title{font-size:23px;white-space:normal}.portal-logo-claro{width:68px;height:68px}.portal-logo-logistica{width:118px;height:56px}.portal-sep{height:42px}.indicador-card-link{min-height:158px;padding:21px 14px 18px}.indicador-card-titulo{font-size:.92rem}.indicador-card-simbolo{width:54px;height:54px;border-radius:17px;font-size:26px}}
@media(max-width:580px){.portal-head{padding:14px 12px}.portal-brand{display:grid;grid-template-columns:auto 1px minmax(160px,1fr) 1px auto;gap:8px}.portal-title{font-size:17px}.portal-logo-claro{width:52px;height:52px}.portal-logo-logistica{width:88px;height:44px}.portal-sep{height:34px}.portal-subtitle{font-size:11px}}




/* CONTROLES OPERACIONAIS - MODELO UNICO E LIMPO */
.block-container{padding-top:3.5rem!important}
.portal-head{min-height:126px!important;padding:20px 26px 16px!important;margin:-.25rem -1.25rem 18px!important;border-radius:0 0 24px 24px!important}
.portal-brand{min-height:88px!important;padding-top:0!important}

/* Linha abaixo da barra: areas na esquerda, usuario e sair na direita */
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor){display:grid!important;grid-template-columns:minmax(480px,600px) 1fr 190px!important;align-items:start!important;column-gap:18px!important;width:100%!important;margin:0 0 18px!important}
.menu-model-anchor,.exit-model-anchor{display:none!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor)>div:nth-child(1){width:100%!important;min-width:0!important;max-width:none!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor)>div:nth-child(2){width:100%!important;min-width:0!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor)>div:nth-child(3){width:190px!important;min-width:190px!important;max-width:190px!important;justify-self:end!important}

/* Armazenagem, Triagem e Reversa exatamente como o segmented control do login */
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"]{width:100%!important;display:flex!important;justify-content:flex-start!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"]>div{display:grid!important;grid-template-columns:repeat(3,minmax(0,1fr))!important;gap:0!important;width:100%!important;min-height:40px!important;background:#fff!important;border:1px solid #c8c8c8!important;border-radius:10px!important;overflow:hidden!important;box-shadow:none!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button,
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] label{width:100%!important;min-width:0!important;max-width:none!important;height:40px!important;min-height:40px!important;margin:0!important;padding:0 18px!important;border:0!important;border-right:1px solid #d0d0d0!important;border-radius:0!important;background:#fff!important;color:#111!important;box-shadow:none!important;transform:none!important;opacity:1!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button:last-child,
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] label:last-child{border-right:0!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button *,
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] label *{color:#111!important;font-size:1rem!important;font-weight:400!important;line-height:1!important;white-space:nowrap!important;overflow:visible!important;text-overflow:clip!important;opacity:1!important}
/* Selecionado igual ao Entrar: rosa claro, contorno e texto vermelho */
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button[aria-checked="true"],
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button[aria-pressed="true"],
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button[data-state="on"],
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] label:has(input:checked){background:#fff1f1!important;color:#ff313b!important;box-shadow:inset 0 0 0 1px #ff313b!important;border-color:#ff313b!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button[aria-checked="true"] *,
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button[aria-pressed="true"] *,
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button[data-state="on"] *,
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] label:has(input:checked) *{color:#ff313b!important;font-weight:400!important;opacity:1!important}

/* Usuario e Sair. Sair no mesmo modelo, dimensoes e cores */
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) .header-user-name{text-align:center!important;color:#111!important;font-size:.95rem!important;font-weight:800!important;white-space:nowrap!important;padding:0 0 7px!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) .st-key-btn_sair_header,
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) .st-key-btn_sair_header [data-testid="stButton"]{width:100%!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) .st-key-btn_sair_header button{width:100%!important;height:40px!important;min-height:40px!important;margin:0!important;padding:0 18px!important;border:1px solid #c8c8c8!important;border-radius:10px!important;background:#fff!important;color:#111!important;box-shadow:none!important;transform:none!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) .st-key-btn_sair_header button p,
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) .st-key-btn_sair_header button span{color:#111!important;font-size:1rem!important;font-weight:400!important;opacity:1!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) .st-key-btn_sair_header button:hover{background:#fff1f1!important;border-color:#ff313b!important;box-shadow:inset 0 0 0 1px #ff313b!important}
div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) .st-key-btn_sair_header button:hover *{color:#ff313b!important}

/* Cabecalho compacto nas telas sem usuario */
body:not(:has(.menu-model-anchor)) .portal-head{min-height:126px!important;padding:20px 26px 16px!important}
body:not(:has(.menu-model-anchor)) .portal-brand{min-height:88px!important;padding-top:0!important}

@media(max-width:900px){
 .block-container{padding-top:3.2rem!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor){grid-template-columns:1fr 190px!important;row-gap:10px!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor)>div:nth-child(1){grid-column:1/2!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor)>div:nth-child(2){display:none!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor)>div:nth-child(3){grid-column:2/3!important}
}
@media(max-width:580px){
 .block-container{padding-top:3rem!important}
 .portal-head{min-height:158px!important;padding:18px 10px 16px!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor){grid-template-columns:1fr!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor)>div:nth-child(1){grid-column:1!important;width:100%!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor)>div:nth-child(3){grid-column:1!important;width:160px!important;min-width:160px!important;justify-self:end!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button,
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] label{padding:0 5px!important;height:40px!important;min-height:40px!important}
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] button *,
 div[data-testid="stHorizontalBlock"]:has(.menu-model-anchor) [data-testid="stSegmentedControl"] label *{font-size:.78rem!important}
}

/* ASSETS EXTERNOS E RESPONSIVIDADE ESTAVEL */
html,body,.stApp,[data-testid="stAppViewContainer"]{max-width:100%!important;overflow-x:hidden!important}
@media(max-width:900px){
 .block-container{padding-top:2.4rem!important;padding-left:.9rem!important;padding-right:.9rem!important}
 .portal-head,body:not(:has(.menu-model-anchor)) .portal-head{min-height:0!important;height:auto!important;width:100%!important;max-width:100%!important;margin:0 0 14px!important;padding:14px 16px!important;box-sizing:border-box!important;overflow:hidden!important}
 .portal-brand,body:not(:has(.menu-model-anchor)) .portal-brand{display:grid!important;grid-template-columns:70px 1px minmax(0,1fr) 1px 110px!important;align-items:center!important;justify-items:center!important;gap:10px!important;width:100%!important;max-width:100%!important;min-height:72px!important;height:auto!important;padding:0!important;margin:0!important;box-sizing:border-box!important;flex-wrap:nowrap!important}
 .portal-logo-claro{grid-column:1!important;width:66px!important;height:66px!important;max-width:66px!important;object-fit:contain!important}
 .portal-brand>.portal-sep:nth-of-type(1){grid-column:2!important;height:40px!important}
 .portal-title{grid-column:3!important;min-width:0!important;width:100%!important;max-width:100%!important;margin:0!important;padding:0 4px!important;text-align:center!important;font-size:clamp(1.12rem,3.2vw,1.55rem)!important;line-height:1.12!important;white-space:normal!important;word-break:normal!important;overflow-wrap:normal!important;writing-mode:horizontal-tb!important}
 .portal-brand>.portal-sep:nth-of-type(2){grid-column:4!important;height:40px!important}
 .portal-logo-logistica{grid-column:5!important;width:104px!important;height:54px!important;max-width:104px!important;object-fit:contain!important}
}
@media(max-width:580px){
 .block-container{padding-top:2.15rem!important;padding-left:.5rem!important;padding-right:.5rem!important}
 .portal-head,body:not(:has(.menu-model-anchor)) .portal-head{min-height:0!important;height:auto!important;margin:0 0 12px!important;padding:10px 8px!important;border-radius:0 0 16px 16px!important}
 .portal-brand,body:not(:has(.menu-model-anchor)) .portal-brand{display:grid!important;grid-template-columns:50px 1px minmax(0,1fr) 1px 72px!important;align-items:center!important;justify-items:center!important;gap:5px!important;min-height:58px!important;height:auto!important;width:100%!important;max-width:100%!important;padding:0!important;margin:0!important}
 .portal-logo-claro{grid-column:1!important;width:48px!important;height:48px!important;max-width:48px!important}
 .portal-brand>.portal-sep:nth-of-type(1){grid-column:2!important;width:1px!important;height:30px!important}
 .portal-title{grid-column:3!important;width:100%!important;min-width:0!important;max-width:100%!important;padding:0 2px!important;font-size:clamp(.72rem,3.55vw,.94rem)!important;line-height:1.1!important;white-space:normal!important;word-break:normal!important;overflow-wrap:normal!important;writing-mode:horizontal-tb!important;text-align:center!important}
 .portal-brand>.portal-sep:nth-of-type(2){grid-column:4!important;width:1px!important;height:30px!important}
 .portal-logo-logistica{grid-column:5!important;width:69px!important;height:40px!important;max-width:69px!important}
 .st-key-modo [data-testid="stSegmentedControl"]>div,.st-key-modo [data-testid="stSegmentedControl"]>div>div{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;grid-auto-flow:row!important;gap:6px!important;width:100%!important;max-width:100%!important;border:0!important;background:transparent!important;overflow:visible!important}
 .st-key-modo [data-testid="stSegmentedControl"] button,.st-key-modo [data-testid="stSegmentedControl"] label{width:100%!important;min-width:0!important;max-width:none!important;min-height:44px!important;height:auto!important;margin:0!important;padding:7px 5px!important;border:1px solid #c8c8c8!important;border-radius:10px!important;background:#fff!important}
 .st-key-modo [data-testid="stSegmentedControl"] button *,.st-key-modo [data-testid="stSegmentedControl"] label *{font-size:.78rem!important;line-height:1.12!important;white-space:normal!important;text-align:center!important}
}

/* Cards funcionais com registro de acesso */
.indicador-card-conteudo{position:relative;display:flex;min-height:150px;padding:22px 16px 16px;border:1px solid rgba(218,41,28,.14);border-radius:22px 22px 8px 8px;background:linear-gradient(145deg,#fff,#fff6f3);box-shadow:0 8px 20px rgba(79,20,20,.09);flex-direction:column;align-items:center;justify-content:center;text-align:center}
.indicador-card-conteudo:before{content:"";position:absolute;left:0;top:0;width:100%;height:5px;background:linear-gradient(90deg,#b51f25,#da291c 50%,#f47b45)}
.indicador-card-conteudo + div[data-testid="stButton"] button{border-radius:8px 8px 14px 14px!important;border:1px solid rgba(218,41,28,.25)!important;background:#fff!important;color:#b51f25!important;font-weight:800!important}
.indicador-card-conteudo + div[data-testid="stButton"] button:hover{background:#fff1f1!important;border-color:#da291c!important}
@media(max-width:580px){.indicador-card-conteudo{min-height:120px;padding:16px 12px 12px;border-radius:17px 17px 8px 8px}}

/* Card funcional único, sem botão Abrir separado */
[class*="st-key-card_indicador_"] button{min-height:216px!important;width:100%!important;padding:24px 16px!important;border:1px solid rgba(218,41,28,.16)!important;border-top:5px solid #ed5b35!important;border-radius:22px!important;background:linear-gradient(145deg,#fff,#fff6f3)!important;box-shadow:0 10px 28px rgba(79,20,20,.10)!important;color:#202231!important;white-space:pre-line!important;transition:transform .2s ease,box-shadow .2s ease!important}
[class*="st-key-card_indicador_"] button p{font-size:1rem!important;line-height:1.55!important;font-weight:850!important;white-space:pre-line!important;text-align:center!important}
[class*="st-key-card_indicador_"] button p:first-line{font-size:2rem!important;line-height:2!important}
[class*="st-key-card_indicador_"] button:hover{transform:translateY(-5px)!important;border-color:#da291c!important;box-shadow:0 18px 36px rgba(122,25,25,.18)!important;background:linear-gradient(145deg,#fff,#fff1ed)!important}
@media(max-width:580px){[class*="st-key-card_indicador_"] button{min-height:150px!important;padding:18px 10px!important;border-radius:17px!important}[class*="st-key-card_indicador_"] button p{font-size:.88rem!important}}

/* Cards mais estreitos, compactos e centralizados */
div[data-testid="stHorizontalBlock"]:has([class*="st-key-card_indicador_"]){
  width:min(100%,1480px)!important;
  max-width:1480px!important;
  margin-left:auto!important;
  margin-right:auto!important;
  gap:18px!important;
  justify-content:center!important;
}
div[data-testid="stHorizontalBlock"]:has([class*="st-key-card_indicador_"])>div{
  min-width:0!important;
}
[class*="st-key-card_indicador_"] button{
  min-height:174px!important;
  height:174px!important;
  padding:18px 12px!important;
  border-radius:18px!important;
}
[class*="st-key-card_indicador_"] button p{
  font-size:.94rem!important;
  line-height:1.35!important;
}
[class*="st-key-card_indicador_"] button p:first-line{
  font-size:1.75rem!important;
  line-height:1.65!important;
}
@media(max-width:1200px){
  div[data-testid="stHorizontalBlock"]:has([class*="st-key-card_indicador_"]){
    width:100%!important;
    gap:12px!important;
  }
  [class*="st-key-card_indicador_"] button{
    min-height:164px!important;
    height:164px!important;
    padding:16px 10px!important;
  }
  [class*="st-key-card_indicador_"] button p{font-size:.86rem!important}
}
@media(max-width:900px){
  div[data-testid="stHorizontalBlock"]:has([class*="st-key-card_indicador_"]){
    display:grid!important;
    grid-template-columns:repeat(2,minmax(0,1fr))!important;
    gap:12px!important;
  }
  div[data-testid="stHorizontalBlock"]:has([class*="st-key-card_indicador_"])>div{
    width:100%!important;
    min-width:0!important;
    max-width:none!important;
    flex:none!important;
  }
  [class*="st-key-card_indicador_"] button{
    min-height:150px!important;
    height:150px!important;
  }
}
@media(max-width:580px){
  div[data-testid="stHorizontalBlock"]:has([class*="st-key-card_indicador_"]){
    grid-template-columns:1fr!important;
    gap:10px!important;
  }
  [class*="st-key-card_indicador_"] button{
    min-height:126px!important;
    height:126px!important;
    padding:14px 10px!important;
    border-radius:15px!important;
  }
  [class*="st-key-card_indicador_"] button p{
    font-size:.86rem!important;
    line-height:1.25!important;
  }
}

/* Informações discretas de periodicidade e última atualização */
[class*="st-key-card_indicador_"] button{
  min-height:190px!important;
  height:190px!important;
}
[class*="st-key-card_indicador_"] button p{
  white-space:pre-line!important;
  line-height:1.32!important;
}
[class*="st-key-card_indicador_"] button p::first-line{
  font-size:1.72rem!important;
}
@media(max-width:1200px){
  [class*="st-key-card_indicador_"] button{min-height:180px!important;height:180px!important}
}
@media(max-width:900px){
  [class*="st-key-card_indicador_"] button{min-height:166px!important;height:166px!important}
}
@media(max-width:580px){
  [class*="st-key-card_indicador_"] button{min-height:142px!important;height:142px!important}
}

/* Card com título destacado e metadados discretos no rodapé */
.card-indicador-visual{
  position:relative;
  display:flex;
  flex-direction:column;
  justify-content:center;
  align-items:center;
  width:100%;
  height:190px;
  box-sizing:border-box;
  padding:22px 16px 34px;
  overflow:hidden;
  border:1px solid rgba(218,41,28,.16);
  border-top:5px solid #ed5b35;
  border-radius:18px;
  background:linear-gradient(145deg,#fff,#fff6f3);
  box-shadow:0 10px 28px rgba(79,20,20,.10);
  pointer-events:none;
  transition:transform .2s ease,box-shadow .2s ease,border-color .2s ease;
}
.card-indicador-principal{
  display:flex;
  align-items:center;
  justify-content:center;
  gap:7px;
  width:100%;
  text-align:center;
}
.card-indicador-icone{font-size:1.12rem;line-height:1}
.card-indicador-titulo{
  color:#202231;
  font-size:.94rem;
  font-weight:850;
  line-height:1.28;
}
.card-indicador-rodape{
  position:absolute;
  left:10px;
  right:10px;
  bottom:13px;
  color:#777b85;
  font-size:.67rem;
  font-weight:400;
  line-height:1.15;
  text-align:center;
  white-space:normal;
}
/* O botão Streamlit fica transparente sobre o card inteiro. */
[class*="st-key-card_indicador_"]{
  position:relative!important;
  z-index:3!important;
  height:190px!important;
  margin-top:-190px!important;
}
[class*="st-key-card_indicador_"] button{
  width:100%!important;
  min-height:190px!important;
  height:190px!important;
  padding:0!important;
  border:0!important;
  border-radius:18px!important;
  background:transparent!important;
  box-shadow:none!important;
  color:transparent!important;
  opacity:1!important;
}
[class*="st-key-card_indicador_"] button p{font-size:0!important;color:transparent!important}
div[data-testid="stVerticalBlock"]:has(> .card-indicador-visual):hover .card-indicador-visual{
  transform:translateY(-4px);
  border-color:#da291c;
  box-shadow:0 16px 34px rgba(122,25,25,.16);
}
@media(max-width:1200px){
  .card-indicador-visual,[class*="st-key-card_indicador_"],[class*="st-key-card_indicador_"] button{
    height:180px!important;min-height:180px!important;
  }
  [class*="st-key-card_indicador_"]{margin-top:-180px!important}
}
@media(max-width:900px){
  .card-indicador-visual,[class*="st-key-card_indicador_"],[class*="st-key-card_indicador_"] button{
    height:166px!important;min-height:166px!important;
  }
  [class*="st-key-card_indicador_"]{margin-top:-166px!important}
  .card-indicador-rodape{font-size:.65rem;bottom:11px}
}
@media(max-width:580px){
  .card-indicador-visual,[class*="st-key-card_indicador_"],[class*="st-key-card_indicador_"] button{
    height:142px!important;min-height:142px!important;
  }
  .card-indicador-visual{padding:16px 10px 30px;border-radius:15px}
  [class*="st-key-card_indicador_"]{height:142px!important;margin-top:-142px!important}
  [class*="st-key-card_indicador_"] button{border-radius:15px!important}
  .card-indicador-titulo{font-size:.86rem}
  .card-indicador-rodape{font-size:.62rem;bottom:9px}
}

/* Refinamento final da tipografia dos cards */
.card-indicador-titulo{
  font-size:1.01rem!important;
  line-height:1.30!important;
  font-weight:850!important;
}
.card-indicador-rodape{
  color:#565b65!important;
  font-size:.73rem!important;
  font-weight:400!important;
  line-height:1.18!important;
  bottom:13px!important;
}
@media(max-width:1200px){
  .card-indicador-titulo{font-size:.97rem!important}
  .card-indicador-rodape{font-size:.71rem!important}
}
@media(max-width:900px){
  .card-indicador-titulo{font-size:.93rem!important}
  .card-indicador-rodape{font-size:.69rem!important;bottom:11px!important}
}
@media(max-width:580px){
  .card-indicador-titulo{font-size:.89rem!important}
  .card-indicador-rodape{font-size:.66rem!important;bottom:9px!important}
}

/* Mantem exatamente as mesmas cores do card durante hover, foco e clique */
.card-indicador-visual:hover,
div[data-testid="stVerticalBlock"]:has(> .card-indicador-visual):hover .card-indicador-visual,
div[data-testid="stVerticalBlock"]:has(> .card-indicador-visual):focus-within .card-indicador-visual{
  background:linear-gradient(145deg,#fff,#fff6f3)!important;
  border-color:rgba(218,41,28,.16)!important;
  border-top-color:#ed5b35!important;
  box-shadow:0 10px 28px rgba(79,20,20,.10)!important;
  transform:none!important;
  filter:none!important;
}
[class*="st-key-card_indicador_"] button,
[class*="st-key-card_indicador_"] button:hover,
[class*="st-key-card_indicador_"] button:focus,
[class*="st-key-card_indicador_"] button:focus-visible,
[class*="st-key-card_indicador_"] button:active{
  background:transparent!important;
  background-color:transparent!important;
  border:0!important;
  box-shadow:none!important;
  color:transparent!important;
  opacity:1!important;
  transform:none!important;
  filter:none!important;
  outline:none!important;
}
[class*="st-key-card_indicador_"] button:hover *,
[class*="st-key-card_indicador_"] button:focus *,
[class*="st-key-card_indicador_"] button:active *{
  background:transparent!important;
  color:transparent!important;
}

/* Hover: desloca o card para cima sem alterar fundo, bordas ou cores */
.card-indicador-visual:hover,
div[data-testid="stVerticalBlock"]:has(> .card-indicador-visual):hover .card-indicador-visual,
div[data-testid="stVerticalBlock"]:has(> .card-indicador-visual):focus-within .card-indicador-visual{
  background:linear-gradient(145deg,#fff,#fff6f3)!important;
  border-color:rgba(218,41,28,.16)!important;
  border-top-color:#ed5b35!important;
  box-shadow:0 16px 34px rgba(122,25,25,.16)!important;
  transform:translateY(-4px)!important;
  filter:none!important;
}
[class*="st-key-card_indicador_"] button:hover,
[class*="st-key-card_indicador_"] button:focus,
[class*="st-key-card_indicador_"] button:focus-visible,
[class*="st-key-card_indicador_"] button:active{
  background:transparent!important;
  background-color:transparent!important;
  border:0!important;
  box-shadow:none!important;
  color:transparent!important;
  opacity:1!important;
  transform:none!important;
  filter:none!important;
  outline:none!important;
}

/* Correcao definitiva do hover: aplica o movimento na coluna que contem o botao transparente */
div[data-testid="stColumn"]:has([class*="st-key-card_indicador_"] button:hover) .card-indicador-visual,
div[data-testid="column"]:has([class*="st-key-card_indicador_"] button:hover) .card-indicador-visual,
div[data-testid="stColumn"]:has([class*="st-key-card_indicador_"]:hover) .card-indicador-visual,
div[data-testid="column"]:has([class*="st-key-card_indicador_"]:hover) .card-indicador-visual{
  background:linear-gradient(145deg,#fff,#fff6f3)!important;
  border-color:rgba(218,41,28,.16)!important;
  border-top-color:#ed5b35!important;
  box-shadow:0 16px 34px rgba(122,25,25,.16)!important;
  transform:translateY(-4px)!important;
  filter:none!important;
}
/* A camada clicavel permanece totalmente transparente em todos os estados. */
[class*="st-key-card_indicador_"] button:hover,
[class*="st-key-card_indicador_"] button:focus,
[class*="st-key-card_indicador_"] button:focus-visible,
[class*="st-key-card_indicador_"] button:active{
  background:transparent!important;
  background-color:transparent!important;
  border-color:transparent!important;
  box-shadow:none!important;
  color:transparent!important;
  opacity:1!important;
  filter:none!important;
  outline:none!important;
}

[data-testid="stSidebar"]{background:linear-gradient(180deg,#fff,#f7f8fa);border-right:1px solid #e4e7eb}
[data-testid="stSidebar"] [data-testid="stRadio"] label{padding:.55rem .65rem;border-radius:10px}
[data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked){background:#fff0ee;color:#c5221f;font-weight:750}
.side-brand{font-size:1.15rem;font-weight:850;color:#b51f25}.overview-title{font-size:1.58rem;font-weight:850;color:#202633;margin:.1rem 0 .25rem}
.overview-kpi{min-height:118px;padding:16px 15px;border-radius:16px;background:#fff;border:1px solid #e5e7eb;border-top:4px solid #c9cdd3;box-shadow:0 7px 20px rgba(28,36,48,.07)}
.overview-kpi.positivo{border-top-color:#35a853}.overview-kpi.alerta{border-top-color:#ef8b31}.overview-kpi.destaque{border-top-color:#d52b1e;background:linear-gradient(145deg,#fff,#fff5f2)}
.overview-kpi-label{font-size:.72rem;color:#69707d;text-transform:uppercase;font-weight:750}.overview-kpi-value{font-size:1.45rem;color:#202633;font-weight:850;line-height:1.15;margin:8px 0 4px;overflow-wrap:anywhere}.overview-kpi-detail{font-size:.72rem;color:#707784}
.quick-card{height:122px;padding:15px;border-radius:15px;background:#fff;border:1px solid #e4e6e9;border-top:4px solid #ed5b35;box-shadow:0 7px 18px rgba(35,42,55,.07)}.quick-icon{font-size:1.25rem}.quick-name{font-size:.88rem;font-weight:820;color:#202633;margin:8px 0 7px}.quick-meta{font-size:.68rem;color:#6b7280}

/* Painel executivo escuro inspirado no modelo de referência */
.general-dashboard-title{font-size:1.7rem;color:#202633;font-weight:850;line-height:1.15;margin:.2rem 0}.general-dashboard-subtitle{font-size:.78rem;color:#697481}.demo-badge{margin-top:8px;padding:8px 10px;border-radius:8px;background:#8c10d4;color:#fff;text-align:center;font-size:.66rem;font-weight:850;letter-spacing:.4px}
.general-section-title{font-size:1.03rem;color:#202633;font-weight:820;margin:18px 0 8px;padding-left:9px;border-left:4px solid #e53935}.summary-indicator-card{min-height:148px;border:1px solid #7f8a95;border-top:4px solid var(--accent);border-radius:14px;background:#1a2530;padding:13px 12px;box-shadow:0 5px 14px rgba(0,0,0,.22);box-sizing:border-box}.summary-indicator-name{font-size:.72rem;color:#e9eef3;font-weight:760;line-height:1.2;min-height:34px}.summary-indicator-value{font-size:1.55rem;color:#fff;font-weight:900;margin:7px 0 3px;line-height:1}.summary-indicator-label{font-size:.68rem;color:#c9d2db;font-weight:600}.summary-indicator-detail{font-size:.61rem;color:#8fa0ae;margin-top:9px;line-height:1.2}.chart-panel-title{font-size:.86rem;color:#f2f5f8;font-weight:800;background:#19232e;border:1px solid #65717d;border-bottom:0;border-radius:12px 12px 0 0;padding:9px 11px;margin-top:2px}[data-testid="stVegaLiteChart"]{background:#19232e;border:1px solid #65717d;border-top:0;border-radius:0 0 12px 12px;padding:3px 7px 7px;margin-bottom:10px}@media(max-width:900px){.summary-indicator-card{min-height:132px}.summary-indicator-value{font-size:1.3rem}.general-dashboard-title{font-size:1.4rem}}

/* Visão geral executiva no modelo vermelho/preto */
.cio-title{font-size:1.55rem;font-weight:900;color:#fff;line-height:1.1}.cio-subtitle{font-size:.75rem;color:#a9a3a5;margin-top:4px}.cio-update{font-size:.67rem;color:#aaa;padding:7px 0}.cio-update strong{color:#fff;font-size:.78rem}.demo-strip{background:linear-gradient(90deg,#7d0710,#d21722,#7d0710);color:#fff;text-align:center;font-size:.62rem;font-weight:850;letter-spacing:.7px;padding:5px;border-radius:6px;margin:7px 0 11px}.cio-kpi{height:156px;background:linear-gradient(145deg,#1a1013,#0d0b0d);border:1px solid #50272c;border-radius:14px;padding:13px;box-shadow:inset 0 0 20px rgba(180,0,12,.08),0 7px 18px rgba(0,0,0,.3);position:relative}.cio-kpi-head{display:flex;align-items:center;gap:8px}.cio-kpi-icon{display:flex;align-items:center;justify-content:center;width:42px;height:42px;border-radius:50%;background:linear-gradient(145deg,#ef2630,#a70710);font-size:1.3rem}.cio-kpi-title{font-size:.62rem;color:#f4f0f1;font-weight:850;line-height:1.2}.cio-kpi-value{font-size:1.35rem;color:#fff;font-weight:900;margin:10px 0 2px}.cio-kpi-unit{font-size:.62rem;color:#aaa}.cio-kpi-change{font-size:.58rem;font-weight:750;position:absolute;bottom:11px;left:13px}.cio-spark{position:absolute;right:10px;bottom:8px;color:#d7202c;font-size:1.15rem}.cio-panel-title{background:#120d0f;border:1px solid #50272c;border-bottom:0;border-radius:13px 13px 0 0;color:#fff;font-size:.76rem;font-weight:900;padding:10px 12px}.cio-panel-sub{background:#120d0f;color:#999;font-size:.6rem;padding:0 12px 7px;border-left:1px solid #50272c;border-right:1px solid #50272c}.alert-count{background:#c1121f;border-radius:10px;padding:2px 7px;margin-left:5px}.cio-alert{display:grid;grid-template-columns:28px 1fr 42px;gap:7px;align-items:center;background:#100c0e;border:1px solid #3a2428;border-top:0;padding:9px;color:#eee;font-size:.66rem}.cio-alert small{display:block;color:#a6a0a2;margin-top:3px}.cio-alert em{font-style:normal;color:#d0444b;font-size:.58rem;text-align:right}.project-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:5px;background:#100c0e;border:1px solid #50272c;padding:9px}.project-grid div{background:#171013;border:1px solid #41282b;padding:8px;border-radius:8px}.project-grid b,.project-grid small{display:block;color:#bbb;font-size:.58rem}.project-grid strong{display:block;color:#fff;font-size:1.25rem;margin:6px 0}.financial-row{display:grid;grid-template-columns:repeat(3,1fr);background:#100c0e;border:1px solid #50272c;border-top:0;padding:10px}.financial-row div{border-right:1px solid #3c292c;text-align:center}.financial-row div:last-child{border:0}.financial-row small{display:block;color:#aaa;font-size:.55rem}.financial-row b{display:block;color:#fff;font-size:.84rem;margin-top:5px}.financial-row div:first-child b{color:#26c45a}.cio-highlight{background:#100c0e;border:1px solid #3a2428;border-top:0;color:#ddd;padding:10px;font-size:.66rem}[data-testid="stAppViewContainer"]{background:radial-gradient(circle at 20% 0%,#37080d 0,#12090c 28%,#070708 70%)!important}[data-testid="stVegaLiteChart"]{background:#100c0f!important;border-color:#50272c!important}@media(max-width:900px){.cio-kpi{height:140px}.cio-kpi-value{font-size:1.12rem}.project-grid{grid-template-columns:repeat(2,1fr)}}

/* CORRECAO GLOBAL DE LEGIBILIDADE E TEMA HIBRIDO */
:root{
  --cio-page:#f3f5f7;
  --cio-surface:#ffffff;
  --cio-text:#1f2937;
  --cio-muted:#5f6b78;
  --cio-border:#d8dde3;
  --cio-red:#c62026;
  --cio-dark:#100c0f;
}
/* O fundo escuro fica somente na Visao Geral; as demais paginas voltam ao tema claro. */
[data-testid="stAppViewContainer"]{
  background:var(--cio-page)!important;
  color:var(--cio-text)!important;
}
[data-testid="stMainBlockContainer"],.block-container{color:var(--cio-text)!important}
/* Textos gerais e titulos */
[data-testid="stAppViewContainer"] h1,
[data-testid="stAppViewContainer"] h2,
[data-testid="stAppViewContainer"] h3,
[data-testid="stAppViewContainer"] h4,
[data-testid="stAppViewContainer"] p,
[data-testid="stAppViewContainer"] label,
[data-testid="stAppViewContainer"] .stCaption,
[data-testid="stAppViewContainer"] [data-testid="stMarkdownContainer"]{
  color:var(--cio-text);
}
.overview-title{color:#202633!important}
/* Formularios e containers claros */
[data-testid="stForm"],
[data-testid="stExpander"],
[data-testid="stVerticalBlockBorderWrapper"]{
  background:var(--cio-surface)!important;
  color:var(--cio-text)!important;
  border-color:var(--cio-border)!important;
}
[data-testid="stForm"] label,
[data-testid="stForm"] p,
[data-testid="stVerticalBlockBorderWrapper"] p,
[data-testid="stVerticalBlockBorderWrapper"] strong{color:var(--cio-text)!important}
input,textarea,[data-baseweb="select"]>div{
  background:#fff!important;
  color:#17202b!important;
  border-color:#bfc7d1!important;
}
input::placeholder,textarea::placeholder{color:#7b8794!important;opacity:1!important}
/* Metricas, tabelas e mensagens */
[data-testid="stMetric"]{background:#fff!important;border:1px solid var(--cio-border)!important;border-radius:12px!important;padding:12px!important}
[data-testid="stMetricLabel"],[data-testid="stMetricValue"],[data-testid="stMetricDelta"]{color:var(--cio-text)!important}
[data-testid="stDataFrame"],[data-testid="stTable"]{background:#fff!important;color:var(--cio-text)!important;border-radius:12px!important;overflow:hidden!important}
/* Segmented controls */
[data-testid="stSegmentedControl"] button,[data-testid="stSegmentedControl"] label{background:#fff!important;color:#202633!important;border-color:#cfd5dc!important}
[data-testid="stSegmentedControl"] button[aria-pressed="true"],[data-testid="stSegmentedControl"] label:has(input:checked){background:#a50f18!important;color:#fff!important;border-color:#d92832!important}
/* Botoes */
.stButton button,[data-testid="stFormSubmitButton"] button,[data-testid="stDownloadButton"] button{font-weight:750!important}
.stButton button[kind="primary"],[data-testid="stFormSubmitButton"] button[kind="primary"]{background:#c93449!important;color:#fff!important;border-color:#c93449!important}
/* Sidebar clara e legivel */
[data-testid="stSidebar"]{background:#fff!important;color:#202633!important;border-right:1px solid #dde2e8!important}
[data-testid="stSidebar"] *{color:#202633}
[data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked){background:#fdebed!important;color:#b51820!important}
/* Mantem o dashboard executivo escuro e com alto contraste */
.cio-title,.cio-subtitle,.cio-update,.cio-kpi,.cio-panel-title,.cio-panel-sub,.cio-alert,.project-grid,.financial-row,.cio-highlight,.chart-panel-title{color:#fff!important}
.cio-title{color:#fff!important}.cio-subtitle{color:#d8cfd1!important}.cio-update{color:#d7ced0!important}.cio-update strong{color:#fff!important}
.cio-kpi-title,.cio-kpi-value{color:#fff!important}.cio-kpi-unit{color:#d2c7c9!important}.cio-panel-sub{color:#c4b8bb!important}
.cio-alert small{color:#c7bcc0!important}.project-grid b,.project-grid small{color:#d8cfd1!important}.financial-row small{color:#c9bec1!important}.cio-highlight{color:#f0ecee!important}
/* Titulos da Visao Geral sobre fundo escuro */
body:has(.cio-title) [data-testid="stAppViewContainer"]{background:radial-gradient(circle at 20% 0%,#39080d 0,#16090d 30%,#070708 72%)!important}
body:has(.cio-title) [data-testid="stMainBlockContainer"],body:has(.cio-title) .block-container{color:#fff!important}
body:has(.cio-title) [data-testid="stMainBlockContainer"] h1,
body:has(.cio-title) [data-testid="stMainBlockContainer"] h2,
body:has(.cio-title) [data-testid="stMainBlockContainer"] h3,
body:has(.cio-title) [data-testid="stMainBlockContainer"] p,
body:has(.cio-title) [data-testid="stMainBlockContainer"] label{color:#f3f5f7!important}
/* Select do periodo na visao geral */
body:has(.cio-title) [data-baseweb="select"]>div{background:#171015!important;color:#fff!important;border-color:#5b343a!important}
body:has(.cio-title) [data-baseweb="select"] span,body:has(.cio-title) [data-baseweb="select"] svg{color:#fff!important;fill:#fff!important}
/* Links sempre visiveis */
a{color:#0b63ce!important}body:has(.cio-title) a{color:#72b7ff!important}
/* Minha conta */
body:not(:has(.cio-title)) [data-testid="stVerticalBlockBorderWrapper"]{box-shadow:0 4px 14px rgba(31,41,55,.06)!important}
@media(max-width:580px){
  [data-testid="stAppViewContainer"] h1{font-size:1.55rem!important}
  [data-testid="stAppViewContainer"] h2{font-size:1.25rem!important}
}

/* Filtro de CD na Visao Geral */
body:has(.cio-title) [data-testid="stSelectbox"] label{color:#f3f5f7!important;font-size:.65rem!important;font-weight:700!important}
body:has(.cio-title) [data-testid="stSelectbox"]>div>div{min-height:40px!important}

/* Tabela executiva dos CDs, alinhada ao restante da Visao Geral */
.cio-table-wrap{background:#100c0f;border:1px solid #55262c;border-radius:14px;overflow:auto;max-height:300px;margin-top:8px}
.cio-table{width:100%;border-collapse:collapse;color:#f4f5f7;font-size:.76rem}
.cio-table th{position:sticky;top:0;background:#1c1115;color:#f7f7f8;text-align:left;padding:11px 10px;border-bottom:1px solid #643038;font-size:.67rem;text-transform:uppercase;letter-spacing:.35px}
.cio-table td{padding:11px 10px;border-bottom:1px solid #352126;color:#e9e4e5}
.cio-table tbody tr:hover{background:#211318}
.cio-table tbody tr:last-child td{border-bottom:0}

/* Destaques executivos de melhor e pior desempenho */
.decision-card{border:1px solid #593038;background:linear-gradient(145deg,#160d11,#0d0a0c);border-radius:13px;padding:12px 14px;min-height:88px;box-shadow:0 8px 22px rgba(0,0,0,.22)}
.decision-card span{display:block;font-size:.64rem;font-weight:900;letter-spacing:.45px;color:#cfc4c7;margin-bottom:5px}.decision-card strong{display:block;color:#fff;font-size:1.02rem;line-height:1.15}.decision-card small{display:block;color:#bfb3b7;font-size:.68rem;margin-top:5px}.decision-card.good{border-left:4px solid #1dc267;background:linear-gradient(145deg,rgba(24,184,75,.14),#0d0a0c 55%)}.decision-card.bad{border-left:4px solid #ef3340;background:linear-gradient(145deg,rgba(239,51,64,.16),#0d0a0c 55%)}
.cio-table-wrap.enhanced{max-height:330px}.cio-table tr.ok{background:rgba(29,194,103,.06)}.cio-table tr.risk{background:rgba(239,51,64,.08)}.cio-table tr.warn{background:rgba(245,166,35,.05)}
.status-pill{display:inline-block;border-radius:999px;padding:3px 8px;font-size:.58rem;font-weight:900;white-space:nowrap}.status-pill.ok{background:rgba(29,194,103,.18);color:#5ce694}.status-pill.warn{background:rgba(245,166,35,.18);color:#ffc75d}.status-pill.risk{background:rgba(239,51,64,.18);color:#ff7580}
@media(max-width:900px){.decision-card{min-height:78px;margin-bottom:5px}.cio-table{min-width:650px}}

/* Card consolidado de SLA de Separacao e Faturamento */
.sla-summary{margin:13px 0 14px;background:linear-gradient(135deg,#180d11,#0c090b);border:1px solid #5a2c33;border-radius:15px;overflow:hidden;box-shadow:0 9px 25px rgba(0,0,0,.22)}
.sla-summary-head{display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid #452329;background:linear-gradient(90deg,rgba(203,24,35,.20),transparent)}
.sla-summary-head span{font-size:.74rem;font-weight:950;color:#fff;letter-spacing:.45px}.sla-summary-head small{font-size:.65rem;color:#c9bdc0}
.sla-summary-grid{display:grid;grid-template-columns:repeat(4,1fr)}
.sla-mini{position:relative;padding:11px 15px 13px;border-right:1px solid #3d2429;min-height:92px}.sla-mini:last-child{border-right:0}.sla-mini span{display:block;color:#bfb4b7;font-size:.61rem;font-weight:850;letter-spacing:.4px}.sla-mini strong{display:block;color:#fff;font-size:1.55rem;line-height:1.2;margin:6px 0 3px}.sla-mini small{display:block;color:#9f9498;font-size:.60rem}.sla-mini:before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px}.sla-mini.d0:before{background:#1479df}.sla-mini.d1:before{background:#f5a623}.sla-mini.d2:before{background:#1dc267}.sla-mini.total:before{background:#ef3340}
@media(max-width:900px){.sla-summary-grid{grid-template-columns:repeat(2,1fr)}.sla-mini:nth-child(2){border-right:0}.sla-mini:nth-child(-n+2){border-bottom:1px solid #3d2429}}
@media(max-width:580px){.sla-summary-head{align-items:flex-start;flex-direction:column;gap:4px}.sla-mini strong{font-size:1.28rem}}

/* Resumo do Nivel de Servico dos OPLs */
.opl-summary{margin:0 0 14px;background:linear-gradient(135deg,#170d11,#0d090b);border:1px solid #5a2c33;border-radius:15px;overflow:hidden;box-shadow:0 9px 25px rgba(0,0,0,.22)}
.opl-summary-head{display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid #452329;background:linear-gradient(90deg,rgba(245,166,35,.13),transparent)}
.opl-summary-head span{font-size:.74rem;font-weight:950;color:#fff;letter-spacing:.45px}.opl-summary-head small{font-size:.65rem;color:#c9bdc0}
.opl-summary-grid{display:grid;grid-template-columns:repeat(6,1fr)}
.opl-mini{position:relative;padding:11px 12px 13px;border-right:1px solid #3d2429;min-height:95px}.opl-mini:last-child{border-right:0}.opl-mini span{display:block;color:#bfb4b7;font-size:.59rem;font-weight:850;letter-spacing:.35px;min-height:24px}.opl-mini strong{display:block;color:#fff;font-size:1.30rem;line-height:1.2;margin:5px 0 3px;white-space:nowrap}.opl-mini small{display:block;color:#9f9498;font-size:.57rem;line-height:1.25}.opl-mini:before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px}.opl-mini.pedidos:before{background:#ef3340}.opl-mini.sla2:before{background:#f5a623}.opl-mini.sla4:before{background:#1dc267}.opl-mini.gap:before{background:#a85be8}.opl-mini.impactados:before{background:#ff6b35}.opl-mini.lead:before{background:#27a8d8}
@media(max-width:1100px){.opl-summary-grid{grid-template-columns:repeat(3,1fr)}.opl-mini:nth-child(3),.opl-mini:nth-child(6){border-right:0}.opl-mini:nth-child(-n+3){border-bottom:1px solid #3d2429}}
@media(max-width:580px){.opl-summary-head{align-items:flex-start;flex-direction:column;gap:4px}.opl-summary-grid{grid-template-columns:repeat(2,1fr)}.opl-mini:nth-child(3){border-right:1px solid #3d2429}.opl-mini:nth-child(even){border-right:0}.opl-mini:nth-child(-n+4){border-bottom:1px solid #3d2429}.opl-mini strong{font-size:1.12rem}}

/* Forecast e Realizado no mesmo padrao dos resumos executivos */
.fcst-summary .sla-mini.realizado:before{background:#1dc267}.fcst-summary .sla-mini.previsao:before{background:#f5a623}.fcst-summary .sla-mini.desvio:before{background:#ef3340}.fcst-summary .sla-mini.acuracidade:before{background:#27a8d8}

/* Resumo executivo final */
.executive-summary{min-height:92px;margin-bottom:9px;padding:12px 14px;border-radius:13px;background:linear-gradient(145deg,#160d11,#0d0a0c);border:1px solid #523038;box-shadow:0 7px 18px rgba(0,0,0,.18)}
.executive-summary span{display:block;color:#bfb4b7;font-size:.61rem;font-weight:900;letter-spacing:.38px;text-transform:uppercase}.executive-summary strong{display:block;color:#fff;font-size:1.03rem;margin:6px 0 3px}.executive-summary small{display:block;color:#b8acb0;font-size:.64rem;line-height:1.3}.executive-summary.good{border-left:4px solid #1dc267}.executive-summary.bad{border-left:4px solid #ef3340}.cio-alert.final-alert{min-height:74px;border:1px solid #43262c;border-radius:11px;margin-bottom:7px;background:#110c0e}.cio-alert.final-alert small{margin-top:3px}

/* Quatro cards executivos principais */
body:has(.cio-title) .cio-kpi{min-height:176px;padding:14px 15px 12px}
body:has(.cio-title) .cio-kpi-value{font-size:1.62rem}
@media(max-width:900px){body:has(.cio-title) .cio-kpi{min-height:164px}}

/* Recebimento de Materiais - Reversa Massivo */
.reversa-summary{margin:0 0 14px;background:linear-gradient(135deg,#170d11,#0d090b);border:1px solid #5a2c33;border-radius:15px;overflow:hidden;box-shadow:0 9px 25px rgba(0,0,0,.22)}
.reversa-summary-head{display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid #452329;background:linear-gradient(90deg,rgba(29,194,103,.14),transparent)}
.reversa-summary-head span{font-size:.74rem;font-weight:950;color:#fff;letter-spacing:.45px}.reversa-summary-head small{font-size:.65rem;color:#c9bdc0}
.reversa-summary-grid{display:grid;grid-template-columns:repeat(6,1fr)}
.reversa-mini{position:relative;text-align:center;padding:11px 10px 12px;border-right:1px solid #3d2429;min-height:128px}.reversa-mini:last-child{border-right:0}
.reversa-mini span{display:block;color:#d8cfd2;font-size:.60rem;font-weight:900;letter-spacing:.35px;min-height:27px}.reversa-mini em{display:block;color:#bcb0b4;font-size:.68rem;font-style:normal;margin:2px 0}.reversa-mini strong{display:block;color:#fff;font-size:1.58rem;line-height:1.18;margin:5px 0 9px}.reversa-mini small{display:flex;align-items:center;justify-content:center;min-height:35px;border-radius:9px;background:rgba(29,194,103,.14);color:#58df8f;font-size:.61rem;font-weight:800;padding:5px 7px;line-height:1.25}
.reversa-mini:before{content:"";position:absolute;left:0;right:0;bottom:0;height:3px;background:#1dc267}.reversa-mini.rev3:before,.reversa-mini.rev4:before{background:#f5a623}.reversa-mini.rev5:before{background:#ef3340}
@media(max-width:1100px){.reversa-summary-grid{grid-template-columns:repeat(3,1fr)}.reversa-mini:nth-child(3),.reversa-mini:nth-child(6){border-right:0}.reversa-mini:nth-child(-n+3){border-bottom:1px solid #3d2429}}
@media(max-width:580px){.reversa-summary-head{align-items:flex-start;flex-direction:column;gap:4px}.reversa-summary-grid{grid-template-columns:repeat(2,1fr)}.reversa-mini:nth-child(3){border-right:1px solid #3d2429}.reversa-mini:nth-child(even){border-right:0}.reversa-mini:nth-child(-n+4){border-bottom:1px solid #3d2429}.reversa-mini strong{font-size:1.34rem}}

/* Faixa unica e fixa de acessos publicos */
div[data-testid="stSegmentedControl"]:has(+ div), [data-testid="stSegmentedControl"]{position:sticky;top:0;z-index:50;background:#fff;padding:7px 9px;border:1px solid #d9dee5;border-radius:10px;box-shadow:0 4px 12px rgba(31,41,55,.08);margin:8px 0 15px}
[data-testid="stSegmentedControl"] button,[data-testid="stSegmentedControl"] label{min-height:34px!important;font-weight:750!important}

.cio-fatura-summary.cio-cv-summary .sla-mini:last-child{grid-column:1/-1;border-right:0;border-bottom:0}
.cio-fatura-summary.cio-cv-summary .sla-mini:nth-child(-n+3){border-bottom:1px solid #3d2429}
/* Faturas: mesmo painel escuro do Forecast, com grade propria. */
.cio-fatura-summary .sla-summary-grid{grid-template-columns:repeat(3,minmax(0,1fr))}
.cio-fatura-summary .sla-mini{min-width:0;text-align:left;border-right:1px solid #3d2429;border-bottom:1px solid #3d2429}
.cio-fatura-summary .sla-mini:nth-child(3n){border-right:0}
.cio-fatura-summary .sla-mini:nth-last-child(-n+3){border-bottom:0}
.cio-fatura-summary .sla-mini:before{background:var(--fatura-acento,#ef3340)}
.cio-fatura-summary .sla-mini strong{overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
@media(max-width:900px){
 .cio-fatura-summary .sla-summary-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
 .cio-fatura-summary .sla-mini:nth-child(n){border-right:1px solid #3d2429;border-bottom:1px solid #3d2429}
 .cio-fatura-summary .sla-mini:nth-child(2n),.cio-fatura-summary .sla-mini:last-child{border-right:0}
 .cio-fatura-summary .sla-mini:last-child{border-bottom:0;grid-column:1/-1}
}
@media(max-width:480px){
 .cio-fatura-summary .sla-summary-grid{grid-template-columns:minmax(0,1fr)}
 .cio-fatura-summary .sla-mini:nth-child(n){border-right:0}
}
</style>
<div class="portal-head portal-head-base">
  <div class="portal-brand">
    <img class="portal-logo-claro" src="https://raw.githubusercontent.com/TorredaLogistica/central-inteligencia-operacional-piloto/main/logo_claro.png?v=2" alt="Claro">
    <span class="portal-sep"></span>
    <div class="portal-title">Central de Inteligência Operacional</div>
    <span class="portal-sep"></span>
    <img class="portal-logo-logistica" src="https://raw.githubusercontent.com/TorredaLogistica/central-inteligencia-operacional-piloto/main/logo_logistica.png?v=2" alt="Logística">
  </div>
</div>
""", unsafe_allow_html=True)

if "modo" not in st.session_state:
    st.session_state.modo = "Entrar"
if "usuario_logado" not in st.session_state:
    st.session_state.usuario_logado = None
if "admin_logado" not in st.session_state:
    st.session_state.admin_logado = None

if st.session_state.admin_logado:
    with conectar() as con:
        pendentes = [dict(x) for x in con.execute("SELECT * FROM solicitacoes WHERE status='PENDENTE' ORDER BY criado_em").fetchall()]
    usuarios_admin = listar_usuarios()

    st.title("Administração")
    url_email_pendente = st.session_state.pop("outlook_email_pendente", None)
    if url_email_pendente:
        url_email_js = json.dumps(url_email_pendente)
        components_html(
            f"<script>window.parent.open({url_email_js}, '_blank', 'noopener,noreferrer');</script>",
            height=0,
        )
        st.info("O e-mail de retorno foi preparado no Outlook Web. Revise a mensagem e clique em Enviar.")
        st.link_button(
            "Abrir e-mail no Outlook Web",
            url_email_pendente,
            use_container_width=True,
        )
    st.markdown(f'<div class="pendencia">{len(pendentes)} solicitação(ões) pendente(s)</div>', unsafe_allow_html=True)
    st.caption("Datas e horários apresentados no fuso de Brasília (America/Sao_Paulo).")
    st.write("")

    aba_pendencias, aba_usuarios, aba_acessos, aba_importacao = st.tabs([
        f"Solicitações pendentes ({len(pendentes)})",
        f"Usuários cadastrados ({len(usuarios_admin)})",
        "Acessos aos indicadores",
        "Backup de usuários",
    ])

    with aba_pendencias:
        if not pendentes:
            st.info("Não existem solicitações pendentes.")
        for item in pendentes:
            titulo = "Novo cadastro" if item["tipo"] == "CADASTRO" else "Redefinição de senha"
            with st.container(border=True):
                st.subheader(f"{titulo} | {item['usuario']}")
                st.write(f"**Nome:** {item['nome_completo'] or 'Cadastro legado'}")
                st.write(f"**E-mail:** {item['email']}")
                st.write(f"**Solicitado em:** {data_hora_brasilia(item['criado_em'])} (Brasília)")
                obs = st.text_input("Observação", key=f"obs_{item['id']}")
                c1, c2 = st.columns(2)
                if c1.button("Aprovar", key=f"aprovar_{item['id']}", type="primary", use_container_width=True):
                    decidir_solicitacao(item["id"], True, st.session_state.admin_logado, obs)
                    st.session_state.outlook_email_pendente = gerar_url_email_status_solicitacao(item, True, obs)
                    st.rerun()
                if c2.button("Rejeitar", key=f"rejeitar_{item['id']}", use_container_width=True):
                    decidir_solicitacao(item["id"], False, st.session_state.admin_logado, obs)
                    st.session_state.outlook_email_pendente = gerar_url_email_status_solicitacao(item, False, obs)
                    st.rerun()

    with aba_usuarios:
        nome_relacao_usuarios = f"Relacao_Usuarios_Torre_{datetime.now(FUSO_BRASILIA).strftime('%Y-%m-%d')}.xlsx"
        st.download_button(
            "Baixar relação de usuários (.xlsx)",
            data=gerar_relacao_usuarios_xlsx(usuarios_admin),
            file_name=nome_relacao_usuarios,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
            key="baixar_relacao_usuarios_xlsx",
        )
        st.caption(
            "A exportação inclui todos os cadastros atuais com nome, usuário, e-mail, perfil, "
            "status e datas de criação, aprovação e atualização."
        )
        st.divider()
        if not usuarios_admin:
            st.info("Nenhum usuário aprovado foi cadastrado ainda.")
        for usuario_item in usuarios_admin:
            nome_exibicao = usuario_item["nome_completo"] or usuario_item["usuario"] or "Cadastro legado"
            status_atual = "Ativo" if usuario_item["ativo"] else "Desativado"
            with st.expander(f"{nome_exibicao} | {status_atual}", expanded=False):
                c1, c2 = st.columns(2)
                with c1:
                    st.write(f"**Nome:** {usuario_item['nome_completo'] or 'Não disponível no cadastro legado'}")
                    st.write(f"**Usuário:** {usuario_item['usuario'] or 'Não disponível no cadastro legado'}")
                    st.write(f"**E-mail:** {usuario_item['email'] or 'Não disponível no cadastro legado'}")
                    st.write(f"**Perfil:** {usuario_item['perfil']}")
                with c2:
                    st.write(f"**Status atual:** {status_atual}")
                    st.write(f"**Criado em:** {data_hora_brasilia(usuario_item['criado_em'])}")
                    st.write(f"**Aprovado em:** {data_hora_brasilia(usuario_item['aprovado_em'])}")
                    st.write(f"**Atualizado em:** {data_hora_brasilia(usuario_item['atualizado_em'])}")

                with st.expander("Editar cadastro", expanded=False):
                    st.caption(
                        "A alteração do usuário ou do e-mail atualizará os hashes utilizados no próximo login. "
                        "A senha atual será preservada."
                    )
                    with st.form(f"editar_usuario_{usuario_item['id']}"):
                        nome_editado = st.text_input(
                            "Nome completo",
                            value=usuario_item["nome_completo"] or "",
                            key=f"editar_nome_{usuario_item['id']}",
                        )
                        usuario_editado = st.text_input(
                            "Nome de usuário",
                            value=usuario_item["usuario"] or "",
                            key=f"editar_login_{usuario_item['id']}",
                        )
                        email_editado = st.text_input(
                            "E-mail corporativo",
                            value=usuario_item["email"] or "",
                            key=f"editar_email_{usuario_item['id']}",
                        )
                        confirmar_edicao = st.checkbox(
                            "Confirmo a atualização dos dados de acesso.",
                            key=f"confirmar_edicao_{usuario_item['id']}",
                        )
                        salvar_edicao = st.form_submit_button(
                            "Salvar alterações",
                            type="primary",
                            use_container_width=True,
                        )
                    if salvar_edicao:
                        if not confirmar_edicao:
                            st.warning("Marque a confirmação antes de salvar as alterações.")
                        else:
                            try:
                                editar_cadastro_usuario(
                                    usuario_item["id"],
                                    nome_editado,
                                    usuario_editado,
                                    email_editado,
                                    st.session_state.admin_logado,
                                )
                                st.success("Cadastro atualizado. O próximo login deverá usar os dados informados.")
                                st.rerun()
                            except ValueError as exc:
                                st.error(str(exc))

                acao1, acao2 = st.columns(2)
                if usuario_item["ativo"]:
                    if acao1.button("Desativar usuário", key=f"desativar_{usuario_item['id']}", use_container_width=True):
                        alterar_status_usuario(usuario_item["id"], False, st.session_state.admin_logado)
                        st.rerun()
                else:
                    if acao1.button("Reativar usuário", key=f"reativar_{usuario_item['id']}", type="primary", use_container_width=True):
                        alterar_status_usuario(usuario_item["id"], True, st.session_state.admin_logado)
                        st.rerun()

                confirmar_exclusao = acao2.checkbox("Confirmar exclusão", key=f"confirma_exclusao_{usuario_item['id']}")
                if acao2.button("Excluir definitivamente", key=f"excluir_{usuario_item['id']}", disabled=not confirmar_exclusao, use_container_width=True):
                    excluir_usuario(usuario_item["id"], st.session_state.admin_logado)
                    st.rerun()

    with aba_acessos:
        exibir_relatorio_acessos(usuarios_admin)

    with aba_importacao:
        st.subheader("Backup de usuários")
        nome_backup = f"backup_usuarios_completo_{datetime.now(FUSO_BRASILIA).strftime('%Y%m%d_%H%M%S')}.json"
        st.download_button(
            "Exportar backup completo de usuários",
            exportar_backup_completo_usuarios(),
            nome_backup,
            "application/json",
            use_container_width=True,
        )
        st.divider()
        st.info(
            "Selecione o backup JSON completo. A restauração inclui usuários novos e atualiza os já existentes, "
            "preservando nomes, credenciais, status, perfil e datas administrativas."
        )
        arquivo_json = st.file_uploader(
            "Selecione o backup_usuarios_completo.json",
            type=["json"],
            accept_multiple_files=False,
            key="importar_usuarios_json",
        )
        confirmar_importacao = st.checkbox(
            "Confirmo que este arquivo contém usuários autorizados para este portal.",
            key="confirmar_importacao_json",
        )
        if st.button(
            "Importar usuários",
            type="primary",
            use_container_width=True,
            disabled=arquivo_json is None or not confirmar_importacao,
            key="btn_importar_usuarios_json",
        ):
            try:
                resultado = importar_usuarios_json_manual(arquivo_json, st.session_state.admin_logado)
                st.success(
                    f"Restauração concluída. Analisados: {resultado['analisados']} | "
                    f"Incluídos: {resultado['incluidos']} | Atualizados: {resultado['atualizados']} | "
                    f"Ignorados: {resultado['ignorados']}."
                )
                if resultado["erros"]:
                    with st.expander("Registros ignorados"):
                        for erro in resultado["erros"]:
                            st.write(f"- {erro}")
                st.session_state["resultado_ultima_importacao"] = resultado
            except ValueError as exc:
                st.error(str(exc))

        st.divider()
        st.subheader("Completar nomes dos cadastros legados em lote")
        st.info(
            "Envie uma planilha XLSX com a guia 'Usuarios' e as colunas nome_completo, usuario e email. "
            "A atualização ocorre quando usuário e e-mail correspondem ao cadastro legado. "
            "Se nome, usuário ou e-mail já existirem, os valores serão substituídos pelos dados atuais da planilha."
        )
        arquivo_xlsx = st.file_uploader(
            "Selecione a Relação Usuários da Central.xlsx",
            type=["xlsx"], accept_multiple_files=False, key="complementar_usuarios_xlsx",
        )
        confirmar_xlsx = st.checkbox(
            "Confirmo que os dados correspondem aos usuários já importados.",
            key="confirmar_complementacao_xlsx",
        )
        if st.button(
            "Completar cadastros legados", type="primary", use_container_width=True,
            disabled=arquivo_xlsx is None or not confirmar_xlsx,
            key="btn_complementar_usuarios_xlsx",
        ):
            try:
                resultado_xlsx = complementar_cadastros_xlsx(arquivo_xlsx, st.session_state.admin_logado)
                st.success(
                    f"Complementação concluída. Analisados: {resultado_xlsx['analisados']} | "
                    f"Complementados: {resultado_xlsx['complementados']} | "
                    f"Já completos: {resultado_xlsx['ja_completos']} | "
                    f"Não localizados: {resultado_xlsx['nao_localizados']} | "
                    f"Ignorados: {resultado_xlsx['ignorados']}."
                )
                if resultado_xlsx["erros"]:
                    with st.expander("Linhas não atualizadas"):
                        for erro in resultado_xlsx["erros"]:
                            st.write(f"- {erro}")
            except ValueError as exc:
                st.error(str(exc))


    if st.button("Sair da administração"):
        st.session_state.admin_logado = None
        st.rerun()
    st.stop()

if st.session_state.usuario_logado:
    exibir_portal_usuario()
    st.stop()

# Faixa única e fixa de acesso público. Mantida uma única instância para evitar
# StreamlitDuplicateElementKey e o carregamento duplicado da tela.
st.markdown('<span class="access-menu-anchor-unico"></span>', unsafe_allow_html=True)
opcoes_acesso = ["Entrar", "Solicitar cadastro", "Esqueci minha senha", "Administrador"]
if st.session_state.get("modo") not in opcoes_acesso:
    st.session_state.modo = "Entrar"
modo_publico = st.segmented_control(
    "Acesso",
    opcoes_acesso,
    key="modo",
    label_visibility="collapsed",
) or "Entrar"

if modo_publico == "Entrar":
    st.subheader("Acesso à Central")
    with st.form("login_unico"):
        usuario = st.text_input("Nome de usuário", key="login_usuario_unico")
        email = st.text_input("E-mail corporativo", key="login_email_unico")
        senha = st.text_input("Senha", type="password", key="login_senha_unico")
        enviar = st.form_submit_button("Entrar", type="primary", use_container_width=True)
    if enviar:
        u = autenticar_usuario(usuario, email, senha)
        if u:
            st.session_state.usuario_logado = u
            st.session_state.pagina_portal_usuario = "🏠 Visão Geral"
            st.rerun()
        st.error("Dados inválidos ou acesso ainda não aprovado.")

elif modo_publico == "Solicitar cadastro":
    st.subheader("Solicitação de cadastro")
    with st.form("cadastro_unico"):
        nome = st.text_input("Nome completo", key="cadastro_nome_unico")
        usuario = st.text_input("Nome de usuário", key="cadastro_usuario_unico")
        email = st.text_input("E-mail corporativo", key="cadastro_email_unico")
        senha = st.text_input("Senha", type="password", key="cadastro_senha_unico")
        confirmar = st.text_input("Confirmar senha", type="password", key="cadastro_confirmar_unico")
        enviar = st.form_submit_button("Enviar para aprovação", type="primary", use_container_width=True)
    if enviar:
        try:
            if senha != confirmar:
                raise ValueError("A confirmação da senha não corresponde.")
            criar_solicitacao_cadastro(nome, usuario, email, senha)
            st.success(
                "Solicitação registrada. O acesso será liberado somente após aprovação do administrador, "
                "e o retorno ocorrerá por e-mail em até 24 horas úteis."
            )
        except ValueError as e:
            st.error(str(e))

elif modo_publico == "Esqueci minha senha":
    st.subheader("Solicitar redefinição de senha")
    with st.form("redefinir_unico"):
        usuario = st.text_input("Nome de usuário", key="senha_usuario_unico")
        email = st.text_input("E-mail corporativo", key="senha_email_unico")
        senha = st.text_input("Nova senha", type="password", key="senha_nova_unico")
        confirmar = st.text_input("Confirmar nova senha", type="password", key="senha_confirmar_unico")
        enviar = st.form_submit_button("Enviar para aprovação", type="primary", use_container_width=True)
    if enviar:
        if senha != confirmar:
            st.error("A confirmação da nova senha não corresponde.")
        else:
            try:
                criar_solicitacao_senha(usuario, email, senha)
                st.success(
                    "Se os dados corresponderem a um cadastro ativo, a solicitação será encaminhada para aprovação, "
                    "e o retorno ocorrerá por e-mail em até 24 horas úteis."
                )
            except ValueError as e:
                st.error(str(e))

else:
    st.subheader("Acesso administrativo")
    with st.form("admin_unico"):
        usuario = st.text_input("Usuário administrador", key="admin_usuario_unico")
        senha = st.text_input("Senha administrativa", type="password", key="admin_senha_unico")
        enviar = st.form_submit_button("Acessar administração", type="primary", use_container_width=True)
    if enviar:
        if credenciais_admin_validas(usuario, senha):
            st.session_state.admin_logado = usuario
            st.rerun()
        st.error("Credenciais administrativas inválidas ou não configuradas.")
