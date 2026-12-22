# ============================================================================
# ARQUIVO: app.py (Versão 57.0 — Regularize Assessoria Rural)
# O QUE ESTE ARQUIVO FAZ:
#   Sistema web multiusuário em Português do Brasil (PT-BR) conectado ao
#   PostgreSQL (Supabase), com:
#   - Admin Master único: regularizesulmg@gmail.com (exclusivo para Configurações do Sistema)
#     (acesso total permanente, protegidos contra desativação/exclusão)
#   - Salvamento Automático ao Trocar de Aba (barra de abas reativa com
#     detecção inteligente de alterações, sem duplicar propostas e sem perder dados)
#   - Gestão de Usuários e Tipos de Autorizações (Aba 6 — somente Admin por senha)
#   - Margem de Crédito Pessoal com caixinhas [ ] para marcar X + Consórcio melhorado
#   - Ordem de Serviço limpa na impressão (Subtotal, % Desconto, sem parcelamento)
#     e painel financeiro espaçoso na tela + liberação pontual de desconto pelo Admin
#   - Análise Produtiva com R$ 0,00 somado ao final e linha inteira para Nome da Propriedade
#   - Município do Banco / Cooperativa (182 cidades num raio de 150 km de Divino - MG)
#   - Busca de CEP multi-provedor (ViaCEP -> BrasilAPI -> OpenCEP) e máscaras CPF/CNPJ
#   - PDFs 100% Preto e Branco, 1 folha A4 equilibrada por documento e marca d'água Regularize
#
#   Você NÃO precisa mexer neste arquivo!
#   - Para alterar dados da empresa/taxas/culturas/linhas/admins: edite config.py
#   - Para alterar senha do banco ou senha mestra: edite Settings -> Secrets no Streamlit
# ============================================================================

import base64
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import ssl
import struct
import subprocess
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.pool import NullPool

from config import (
    ADMIN_MASTER_EMAILS,
    BANCOS_PADRAO,
    CARENCIAS_PADRAO,
    CATALOGO_DOCS_ANEXOS,
    CATALOGO_SERVICOS,
    CONFIG_SISTEMA_PADRAO,
    CULTURAS_MG,
    DOCS_COOBRIGADOS,
    DOCS_IMOVEL,
    DOCS_PROPONENTE,
    DOCUMENTOS_CLIENTE_PADRAO,
    EMPRESA,
    EXIGENCIAS_BANCOS_CREDITO_RURAL,
    FAIXAS_HONORARIOS,
    GRUPOS_LINHAS_CREDITO_PADRAO,
    FORMAS_PAGAMENTO_RECIBO_PADRAO,
    INSTITUICOES_POR_SEDE,
    MUNICIPIOS_BANCOS_150KM_DIVINO,
    PACOTES_BANCOS,
    PALAVRAS_CHAVE_GLEBA_KML,
    PERFIS_AUTORIZACAO,
    PERMISSOES_DESCRICAO,
    REGRAS_ENQUADRAMENTO_MCR_2026_2027,
    SEDES_REGULARIZE,
    STATUS_ENVIO_BANCO_OPCOES,
    TAXA_HONORARIO_CHEIA,
    TIPOS_CLIENTE_PADRAO,
    TIPOS_CREDITO_PESSOAL_PADRAO,
    TIPOS_ENVIO_PADRAO,
    TIPOS_GARANTIA_REAL_PADRAO,
    TODOS_OS_DOCUMENTOS,
)
from doc_analyzer import (
    ROTULOS_CATEGORIAS_DOCS,
    _extrair_texto_rapido_pdf,
    analisar_documento_gemini,
    avaliar_enquadramento_e_banco,
    avaliar_enquadramento_multibanco,
    gerar_mensagem_whatsapp_representante_abs,
    gerar_mensagem_whatsapp_senha_gov_abs,
    gerar_parecer_consolidado_ia,
    gerar_roteiro_audio_gov_abs,
    mapear_plano_correcao_abs,
    identificar_documento_automatico,
    preparar_arquivo_para_upload,
    verificar_validade_documento,
)
from pdf_generator import (
    fmt_cep,
    fmt_doc,
    fmt_input_moeda_br,
    fmt_moeda,
    fmt_pct_br,
    fmt_telefone,
    formatar_colheita_sacas,
    formatar_idade_anos,
    gerar_pdf_bytes,
    parse_moeda_br,
)
from geo_tools import (
    ESTILO_CAMADAS_CAR,
    buscar_coordenada_local_online,
    extrair_geometria_desenho_folium,
    gerar_excel_vertices_utm,
    gerar_geojson_glebas,
    gerar_kml_completo,
    gerar_kmz_google_earth,
    gerar_shapefile_zip_sirgas2000,
    importar_todas_camadas_car_zip,
    latlon_para_utm_sirgas2000,
    limpar_vertices_duplicados_glebas,
    montar_html_mapa_satelite_avancado,
    resolver_centro_inicial_mapa,
    validar_glebas_sicor,
)

try:
    import folium
    from folium.plugins import Draw as FoliumDraw, LocateControl as FoliumLocate, MeasureControl as FoliumMeasure
    from streamlit_folium import st_folium
    TEM_FOLIUM_INTERATIVO = True
except Exception:
    folium = None
    FoliumDraw = None
    FoliumLocate = None
    FoliumMeasure = None
    st_folium = None
    TEM_FOLIUM_INTERATIVO = False

# Fuso horário de Brasília (UTC-3) para exibir horário real do salvamento automático
FUSO_BRASILIA = timezone(timedelta(hours=-3))


def hoje_brasilia():
    """Retorna a data atual oficial no fuso horário de Brasília (UTC-3)."""
    return datetime.now(FUSO_BRASILIA).date()

# ============================================================================
# 1. CONFIGURAÇÃO DA PÁGINA E ESTILO VISUAL DAS ABAS REATIVAS
# ============================================================================
st.set_page_config(
    page_title=f"Sistema Carta-Proposta | {EMPRESA['nome_fantasia']}",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="auto",
)

# Estilo moderno e 100% RESPONSIVO (Desktop com barra fixa em 1 linha | Android/Celular com menu compacto)
st.markdown(
    """
    <style>
    /* 1. Espaço superior seguro abaixo do cabeçalho do Streamlit Cloud */
    .block-container,
    div[data-testid="stMainBlockContainer"] {
        padding-top: 4.1rem !important;
        padding-bottom: 2.5rem !important;
        overflow: visible !important;
    }

    /* 2. Permite que a barra congelada (position: sticky) funcione em qualquer versão do Streamlit */
    div[data-testid="stMainBlockContainer"] > div,
    div[data-testid="stMainBlockContainer"] > div[data-testid="stVerticalBlock"],
    div[data-testid="stMainBlockContainer"] > div > div[data-testid="stVerticalBlock"] {
        overflow: visible !important;
    }

    /* 3. DESKTOP (>= 901px): Barra superior congelada em 1 única linha + esconde seletor mobile */
    @media (min-width: 901px) {
        div[data-testid="stMainBlockContainer"] > div > div[data-testid="stVerticalBlock"] > div:has(div[class*="st-key-btn_nav_"]),
        div[data-testid="stMainBlockContainer"] > div[data-testid="stVerticalBlock"] > div:has(div[class*="st-key-btn_nav_"]),
        div[data-testid="stVerticalBlock"] > div[data-testid="stHorizontalBlock"]:has(div[class*="st-key-btn_nav_"]),
        div[data-testid="stVerticalBlock"] > div[data-testid="stLayoutWrapper"]:has(div[class*="st-key-btn_nav_"]) {
            position: sticky !important;
            top: 3.65rem !important;
            z-index: 999 !important;
            background-color: #FFFFFF !important;
            padding: 0.45rem 0.25rem 0.55rem 0.25rem !important;
            margin-bottom: 0.75rem !important;
            border-bottom: 2px solid #CBD5E1 !important;
            box-shadow: 0 4px 10px -4px rgba(15, 23, 42, 0.14) !important;
        }

        div[data-testid="stHorizontalBlock"]:has(div[class*="st-key-btn_nav_"]) {
            flex-wrap: nowrap !important;
        }

        /* Oculta os menus exclusivos de celular no computador */
        div[class*="st-key-nav_mobile_select"],
        div[data-testid="stElementContainer"]:has(div[class*="st-key-nav_mobile_select"]),
        div[class*="st-key-nav_sidebar_mobile"],
        div[data-testid="stElementContainer"]:has(div[class*="st-key-nav_sidebar_mobile"]) {
            display: none !important;
            height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
        }
    }

    /* Notebooks / telas médias (901px a 1180px): fonte levemente menor para caber 7 abas sem corte */
    @media (min-width: 901px) and (max-width: 1180px) {
        div[class*="st-key-btn_nav_"] button,
        div[class*="st-key-btn_nav_"] button p {
            font-size: 0.72rem !important;
            padding: 0.4rem 0.12rem !important;
        }
    }

    /* 4. Visual dos botões de navegação do topo (Desktop) */
    div[class*="st-key-btn_nav_"] button {
        border-radius: 9px !important;
        padding: 0.45rem 0.2rem !important;
        min-height: 2.55rem !important;
        font-size: 0.80rem !important;
        font-weight: 600 !important;
        line-height: 1.15 !important;
        white-space: nowrap !important;
        transition: all 0.15s ease !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.06) !important;
    }
    div[class*="st-key-btn_nav_"] button p {
        font-size: 0.80rem !important;
        margin: 0 !important;
        white-space: nowrap !important;
    }

    /* Aba inativa */
    div[class*="st-key-btn_nav_"] button[data-testid="stBaseButton-secondary"],
    div[class*="st-key-btn_nav_"] button[kind="secondary"] {
        background-color: #F8FAFC !important;
        border: 1px solid #CBD5E1 !important;
        color: #1E293B !important;
    }
    div[class*="st-key-btn_nav_"] button[data-testid="stBaseButton-secondary"]:hover,
    div[class*="st-key-btn_nav_"] button[kind="secondary"]:hover {
        background-color: #F0FDF4 !important;
        border-color: #166534 !important;
        color: #166534 !important;
    }

    /* Aba ativa (verde Regularize) */
    div[class*="st-key-btn_nav_"] button[data-testid="stBaseButton-primary"],
    div[class*="st-key-btn_nav_"] button[kind="primary"] {
        background-color: #166534 !important;
        border: 1px solid #14532D !important;
        color: #FFFFFF !important;
        box-shadow: 0 2px 6px rgba(22, 101, 52, 0.28) !important;
    }
    div[class*="st-key-btn_nav_"] button[data-testid="stBaseButton-primary"] p,
    div[class*="st-key-btn_nav_"] button[kind="primary"] p {
        color: #FFFFFF !important;
        font-weight: 700 !important;
    }

    /* 5. Botões de Voltar / Avançar no rodapé das páginas */
    div[class*="st-key-btn_rodape_prox_"] button {
        background-color: #166534 !important;
        border: 1px solid #14532D !important;
        color: #FFFFFF !important;
        border-radius: 10px !important;
        min-height: 2.75rem !important;
        font-weight: 600 !important;
    }
    div[class*="st-key-btn_rodape_prox_"] button p {
        color: #FFFFFF !important;
    }
    div[class*="st-key-btn_rodape_ant_"] button {
        border-radius: 10px !important;
        min-height: 2.75rem !important;
        font-weight: 600 !important;
    }

    /* 5B. Lista clicável de arquivos (abre o visualizador automaticamente ao clicar) */
    div[class*="st-key-btn_abrir_doc_"] button,
    div[class*="st-key-btn_arq_a4_"] button {
        justify-content: flex-start !important;
        text-align: left !important;
        border-radius: 9px !important;
        padding: 0.55rem 0.85rem !important;
        min-height: 2.7rem !important;
        font-size: 0.88rem !important;
        line-height: 1.25 !important;
        white-space: normal !important;
    }
    div[class*="st-key-btn_abrir_doc_"] button p,
    div[class*="st-key-btn_arq_a4_"] button p {
        text-align: left !important;
        white-space: normal !important;
        margin: 0 !important;
    }

    /* 6. ANDROID / CELULAR E TABLETS PEQUENOS (<= 900px): Layout 100% responsivo e leve */
    @media (max-width: 900px) {
        /* Aproveita melhor o espaço da tela do celular */
        .block-container,
        div[data-testid="stMainBlockContainer"] {
            padding-top: 2.9rem !important;
            padding-left: 0.75rem !important;
            padding-right: 0.75rem !important;
            padding-bottom: 1.5rem !important;
        }

        /* Oculta completamente a barra fixa de 7 botões (que empilhava e tampava a tela no Android) */
        div[data-testid="stMainBlockContainer"] > div > div[data-testid="stVerticalBlock"] > div:has(div[class*="st-key-btn_nav_"]),
        div[data-testid="stMainBlockContainer"] > div[data-testid="stVerticalBlock"] > div:has(div[class*="st-key-btn_nav_"]),
        div[data-testid="stVerticalBlock"] > div[data-testid="stHorizontalBlock"]:has(div[class*="st-key-btn_nav_"]),
        div[data-testid="stVerticalBlock"] > div[data-testid="stLayoutWrapper"]:has(div[class*="st-key-btn_nav_"]) {
            display: none !important;
            position: static !important;
            height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
            border: none !important;
            box-shadow: none !important;
        }

        /* Menu compacto de 1 linha no topo (NÃO congelado, nunca tampa campos nem teclado Android) */
        div[class*="st-key-nav_mobile_select"] {
            margin-top: 0 !important;
            margin-bottom: 0.55rem !important;
        }
        div[class*="st-key-nav_mobile_select"] div[data-baseweb="select"] > div {
            background-color: #F0FDF4 !important;
            border: 2px solid #166534 !important;
            border-radius: 10px !important;
            min-height: 2.6rem !important;
            color: #14532D !important;
            font-weight: 700 !important;
            font-size: 0.92rem !important;
            box-shadow: 0 2px 6px rgba(22, 101, 52, 0.14) !important;
        }
        div[class*="st-key-nav_mobile_select"] div[data-baseweb="select"] span,
        div[class*="st-key-nav_mobile_select"] div[data-baseweb="select"] div {
            color: #14532D !important;
            font-weight: 700 !important;
        }
        div[class*="st-key-nav_mobile_select"] svg {
            fill: #166534 !important;
            color: #166534 !important;
        }

        /* Limita altura dos menus suspensos (dropdowns) para nunca tomarem a tela inteira no Android */
        div[data-baseweb="popover"] ul[role="listbox"],
        div[data-baseweb="menu"] {
            max-height: 48vh !important;
            overflow-y: auto !important;
            -webkit-overflow-scrolling: touch !important;
        }
        div[data-baseweb="popover"] li[role="option"] {
            padding-top: 0.5rem !important;
            padding-bottom: 0.5rem !important;
            font-size: 0.90rem !important;
        }

        /* Barra lateral proporcional no celular (fácil de fechar tocando fora) */
        section[data-testid="stSidebar"] {
            max-width: 82vw !important;
        }

        /* Abas internas (st.tabs) com rolagem horizontal suave por toque no Android */
        div[data-testid="stTabs"] [role="tablist"] {
            overflow-x: auto !important;
            overflow-y: hidden !important;
            flex-wrap: nowrap !important;
            -webkit-overflow-scrolling: touch !important;
            gap: 0.25rem !important;
            padding-bottom: 2px !important;
        }
        div[data-testid="stTabs"] button[role="tab"] {
            white-space: nowrap !important;
            flex: 0 0 auto !important;
            font-size: 0.84rem !important;
            padding: 0.4rem 0.65rem !important;
        }

        /* Sub-abas da Aba 1 (Dados / Documentos) compactas e confortáveis ao toque */
        div[class*="st-key-btn_subaba_a1_"] button {
            min-height: 2.35rem !important;
            padding: 0.35rem 0.5rem !important;
            font-size: 0.85rem !important;
            border-radius: 9px !important;
        }

        /* Títulos e botões proporcionais para telas pequenas */
        h1 { font-size: 1.45rem !important; }
        h2 { font-size: 1.25rem !important; }
        h3 { font-size: 1.08rem !important; }
        div[data-testid="stMetricValue"] {
            font-size: 1.2rem !important;
        }
        div[class*="st-key-btn_rodape_prox_"] button,
        div[class*="st-key-btn_rodape_ant_"] button {
            min-height: 2.55rem !important;
            font-size: 0.88rem !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def renderizar_visualizador_pdf(pdf_bytes, titulo="Visualizador de PDF", altura=640):
    """
    Visualizador de PDF integrado na tela (SEM precisar baixar o arquivo).
    Usa PDF.js em HTML5 <canvas> com renderização sob demanda (IntersectionObserver):
    - Funciona 100% no Android (Chrome/Samsung Internet), iOS Safari e Computador;
    - Carrega pdf.worker.min.js inline como script para evitar erro CORS em iframes sandbox;
    - Inclui navegação de páginas, zoom (+/-), ajustar à largura e botão Imprimir.
    """
    if not pdf_bytes:
        st.warning("PDF vazio ou indisponível para visualização.")
        return

    b64_pdf = base64.b64encode(bytes(pdf_bytes)).decode("ascii")
    titulo_esc = (
        str(titulo or "Documento PDF")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    tam_kb = max(1, int(round(len(pdf_bytes) / 1024.0)))
    tam_txt = f"{tam_kb / 1024.0:.2f} MB" if tam_kb >= 1024 else f"{tam_kb} KB"

    html_viewer = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<style>
  * {{ box-sizing: border-box; }}
  html, body {{
    margin: 0; padding: 0; width: 100%; height: 100%;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    background: #1E293B; color: #F8FAFC; overflow: hidden;
    display: flex; flex-direction: column;
  }}
  .toolbar {{
    display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
    gap: 6px; padding: 7px 10px; background: #14532D; border-bottom: 1px solid #0F3D21;
    box-shadow: 0 2px 6px rgba(0,0,0,0.25); z-index: 10; flex-shrink: 0;
  }}
  .tb-title {{
    font-size: 13px; font-weight: 700; color: #FFFFFF;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    max-width: 42%;
  }}
  .tb-sub {{
    font-size: 11px; font-weight: 400; color: #BBF7D0; margin-left: 5px;
  }}
  .tb-controls {{
    display: flex; align-items: center; gap: 4px; flex-wrap: wrap;
  }}
  .tb-btn {{
    background: #166534; color: #FFFFFF; border: 1px solid rgba(255,255,255,0.28);
    border-radius: 6px; padding: 4px 8px; font-size: 12px; font-weight: 600;
    cursor: pointer; line-height: 1.2; transition: background 0.15s;
  }}
  .tb-btn:hover {{ background: #15803D; }}
  .tb-btn:active {{ transform: scale(0.97); }}
  .tb-badge {{
    background: rgba(15, 23, 42, 0.45); color: #F8FAFC; border-radius: 6px;
    padding: 4px 8px; font-size: 12px; font-weight: 600; min-width: 58px; text-align: center;
  }}
  #viewer-scroll {{
    flex: 1; overflow-y: auto; overflow-x: auto; padding: 12px 8px 20px 8px;
    -webkit-overflow-scrolling: touch; text-align: center; background: #334155;
  }}
  .page-wrap {{
    position: relative; margin: 0 auto 12px auto; background: #FFFFFF;
    box-shadow: 0 4px 14px rgba(0,0,0,0.35); border-radius: 3px; overflow: hidden;
    display: inline-block; vertical-align: top;
  }}
  .page-wrap canvas {{ display: block; }}
  .page-label {{
    position: absolute; top: 6px; right: 8px;
    background: rgba(15, 23, 42, 0.72); color: #F8FAFC;
    font-size: 10px; font-weight: 600; padding: 2px 6px; border-radius: 4px;
    pointer-events: none;
  }}
  .status-msg {{
    padding: 28px 14px; font-size: 14px; color: #E2E8F0; text-align: center;
  }}
  @media (max-width: 640px) {{
    .toolbar {{ padding: 6px 8px; gap: 5px; }}
    .tb-title {{ max-width: 100%; width: 100%; font-size: 12px; }}
    .tb-btn {{ padding: 5px 7px; font-size: 11px; }}
    .tb-badge {{ padding: 4px 6px; font-size: 11px; min-width: 48px; }}
    #viewer-scroll {{ padding: 8px 4px 16px 4px; }}
  }}
  @media print {{
    html, body {{ background: #FFFFFF !important; overflow: visible !important; height: auto !important; }}
    .toolbar, .page-label {{ display: none !important; }}
    #viewer-scroll {{ overflow: visible !important; padding: 0 !important; background: #FFFFFF !important; }}
    .page-wrap {{ box-shadow: none !important; margin: 0 0 8px 0 !important; page-break-after: always; }}
  }}
</style>
</head>
<body>
  <div class="toolbar">
    <div class="tb-title" title="{titulo_esc}">📄 {titulo_esc} <span class="tb-sub">({tam_txt})</span></div>
    <div class="tb-controls">
      <button class="tb-btn" id="btn-prev" title="Página anterior">◀</button>
      <span class="tb-badge" id="page-ind">— / —</span>
      <button class="tb-btn" id="btn-next" title="Próxima página">▶</button>
      <button class="tb-btn" id="btn-zout" title="Diminuir zoom">➖</button>
      <span class="tb-badge" id="zoom-ind">Auto</span>
      <button class="tb-btn" id="btn-zin" title="Aumentar zoom">➕</button>
      <button class="tb-btn" id="btn-fit" title="Ajustar à largura da tela">↔️</button>
      <button class="tb-btn" id="btn-print" title="Imprimir documento">🖨️</button>
    </div>
  </div>
  <div id="viewer-scroll">
    <div class="status-msg" id="status-msg">⏳ Carregando visualizador de PDF...</div>
  </div>

<script>
(function() {{
  const PDF_B64 = "{b64_pdf}";
  const scrollEl = document.getElementById("viewer-scroll");
  const pageInd = document.getElementById("page-ind");
  const zoomInd = document.getElementById("zoom-ind");

  function base64ToUint8(b64) {{
    const raw = atob(b64);
    const arr = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) arr[i] = raw.charCodeAt(i);
    return arr;
  }}

  function loadScript(url) {{
    return new Promise(function(resolve, reject) {{
      const s = document.createElement("script");
      s.src = url;
      s.async = false;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    }});
  }}

  async function ensurePdfJs() {{
    const cdns = [
      "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174",
      "https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build"
    ];
    for (let i = 0; i < cdns.length; i++) {{
      try {{
        await loadScript(cdns[i] + "/pdf.min.js");
        try {{
          await loadScript(cdns[i] + "/pdf.worker.min.js");
        }} catch (ew) {{
          // fallback: define workerSrc se o script inline falhar
          if (window.pdfjsLib) {{
            window.pdfjsLib.GlobalWorkerOptions.workerSrc = cdns[i] + "/pdf.worker.min.js";
          }}
        }}
        if (window.pdfjsLib) return true;
      }} catch (e) {{}}
    }}
    return false;
  }}

  function showBlobFallback(bytes) {{
    const blob = new Blob([bytes], {{ type: "application/pdf" }});
    const url = URL.createObjectURL(blob);
    scrollEl.innerHTML = '<embed src="' + url + '" type="application/pdf" style="width:100%;height:100%;min-height:540px;border:none;border-radius:4px;" />';
    pageInd.textContent = "PDF";
  }}

  let pdfDoc = null;
  let totalPages = 0;
  let currentPage = 1;
  let zoomFactor = 1.0; // 1.0 = ajustado à largura disponível
  let pageContainers = [];
  let renderedSet = new Set();
  let observer = null;
  let basePageWidth = 595;

  function calcTargetScale(page) {{
    const vp1 = page.getViewport({{ scale: 1.0 }});
    basePageWidth = vp1.width || 595;
    const availW = Math.max(260, scrollEl.clientWidth - 24);
    const fitScale = Math.min(2.2, availW / basePageWidth);
    return Math.max(0.45, Math.min(3.0, fitScale * zoomFactor));
  }}

  async function renderPage(num) {{
    if (!pdfDoc || renderedSet.has(num)) return;
    renderedSet.add(num);
    const wrap = pageContainers[num - 1];
    if (!wrap) return;
    try {{
      const page = await pdfDoc.getPage(num);
      const scale = calcTargetScale(page);
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const vpCss = page.getViewport({{ scale: scale }});
      const vpHi = page.getViewport({{ scale: scale * dpr }});

      wrap.style.width = Math.floor(vpCss.width) + "px";
      wrap.style.height = Math.floor(vpCss.height) + "px";

      let canvas = wrap.querySelector("canvas");
      if (!canvas) {{
        canvas = document.createElement("canvas");
        wrap.insertBefore(canvas, wrap.firstChild);
      }}
      canvas.width = Math.floor(vpHi.width);
      canvas.height = Math.floor(vpHi.height);
      canvas.style.width = Math.floor(vpCss.width) + "px";
      canvas.style.height = Math.floor(vpCss.height) + "px";

      const ctx = canvas.getContext("2d", {{ alpha: false }});
      await page.render({{ canvasContext: ctx, viewport: vpHi }}).promise;
    }} catch (err) {{
      renderedSet.delete(num);
    }}
  }}

  function updateZoomLabel() {{
    zoomInd.textContent = Math.abs(zoomFactor - 1.0) < 0.02 ? "Auto" : Math.round(zoomFactor * 100) + "%";
  }}

  async function buildPagesLayout() {{
    if (!pdfDoc) return;
    renderedSet.clear();
    if (observer) observer.disconnect();
    scrollEl.innerHTML = "";
    pageContainers = [];

    const firstPage = await pdfDoc.getPage(1);
    const sc1 = calcTargetScale(firstPage);
    const vp1 = firstPage.getViewport({{ scale: sc1 }});
    const estW = Math.floor(vp1.width);
    const estH = Math.floor(vp1.height);

    for (let p = 1; p <= totalPages; p++) {{
      const wrap = document.createElement("div");
      wrap.className = "page-wrap";
      wrap.dataset.page = String(p);
      wrap.style.width = estW + "px";
      wrap.style.height = estH + "px";
      const lbl = document.createElement("div");
      lbl.className = "page-label";
      lbl.textContent = p + " / " + totalPages;
      wrap.appendChild(lbl);
      scrollEl.appendChild(wrap);
      pageContainers.push(wrap);
    }}

    observer = new IntersectionObserver(function(entries) {{
      entries.forEach(function(en) {{
        if (en.isIntersecting) {{
          const pn = parseInt(en.target.dataset.page, 10);
          renderPage(pn);
          if (pn + 1 <= totalPages) renderPage(pn + 1);
          currentPage = pn;
          pageInd.textContent = currentPage + " / " + totalPages;
        }}
      }});
    }}, {{ root: scrollEl, rootMargin: "240px 0px", threshold: 0.05 }});

    pageContainers.forEach(function(w) {{ observer.observe(w); }});
    updateZoomLabel();
    pageInd.textContent = "1 / " + totalPages;
    await renderPage(1);
    if (totalPages >= 2) renderPage(2);
  }}

  function scrollToPage(p) {{
    if (!totalPages) return;
    const target = Math.max(1, Math.min(totalPages, p));
    currentPage = target;
    pageInd.textContent = currentPage + " / " + totalPages;
    const el = pageContainers[target - 1];
    if (el) {{
      el.scrollIntoView({{ behavior: "smooth", block: "start" }});
      renderPage(target);
    }}
  }}

  document.getElementById("btn-prev").onclick = function() {{ scrollToPage(currentPage - 1); }};
  document.getElementById("btn-next").onclick = function() {{ scrollToPage(currentPage + 1); }};
  document.getElementById("btn-zin").onclick = function() {{
    zoomFactor = Math.min(2.5, Math.round((zoomFactor + 0.25) * 100) / 100);
    buildPagesLayout();
  }};
  document.getElementById("btn-zout").onclick = function() {{
    zoomFactor = Math.max(0.5, Math.round((zoomFactor - 0.25) * 100) / 100);
    buildPagesLayout();
  }};
  document.getElementById("btn-fit").onclick = function() {{
    zoomFactor = 1.0;
    buildPagesLayout();
  }};
  document.getElementById("btn-print").onclick = async function() {{
    if (!pdfDoc) return;
    for (let p = 1; p <= totalPages; p++) {{
      await renderPage(p);
    }}
    window.print();
  }};

  let resizeTimer = null;
  window.addEventListener("resize", function() {{
    if (Math.abs(zoomFactor - 1.0) < 0.02 && pdfDoc) {{
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(buildPagesLayout, 250);
    }}
  }});

  (async function init() {{
    const bytes = base64ToUint8(PDF_B64);
    const okLib = await ensurePdfJs();
    if (!okLib) {{
      showBlobFallback(bytes);
      return;
    }}
    try {{
      pdfDoc = await window.pdfjsLib.getDocument({{ data: bytes }}).promise;
      totalPages = pdfDoc.numPages || 1;
      await buildPagesLayout();
    }} catch (e) {{
      showBlobFallback(bytes);
    }}
  }})();
}})();
</script>
</body>
</html>"""
    components.html(html_viewer, height=int(altura), scrolling=False)


# ============================================================================
# 2. CONEXÃO SEGURA COM O POSTGRESQL (SUPABASE) E DIAGNÓSTICO AUTOMÁTICO
# ============================================================================
def _mascarar_credenciais_erro(msg):
    """Remove qualquer usuário/senha/URI completa antes de exibir erro técnico na tela."""
    txt = str(msg or "")
    # Mascara postgres(ql)://user:pass@host -> postgres://***:***@host
    txt = re.sub(r"(postgres(?:ql)?(?:\+[a-z0-9_]+)?://)[^@\s]+@", r"\1***:***@", txt, flags=re.I)
    txt = re.sub(r"(password\s*=\s*)['\"]?[^'\"\s]+['\"]?", r"\1***", txt, flags=re.I)
    return txt.strip()


def _normalizar_url_postgres(url_bruta):
    """
    Normaliza a string DATABASE_URL para SQLAlchemy + psycopg v3 e detecta modo Pooler.
    Retorna (url_normalizada, usa_transaction_pooler, eh_psycopg2, aviso_formato).
    """
    url = str(url_bruta or "").strip().strip('"').strip("'")
    if not url:
        return "", False, False, "A variável DATABASE_URL está vazia nos Secrets."

    eh_psycopg2 = "psycopg2" in url.lower()
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)

    parsed = urllib.parse.urlsplit(url)
    host_low = (parsed.hostname or "").lower()
    porta = parsed.port
    eh_local = host_low in ("localhost", "127.0.0.1", "::1")
    usa_tx_pooler = (porta == 6543)

    # Garante sslmode=require para bancos remotos (exigência do Supabase)
    query_params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if not eh_local and "sslmode" not in {k.lower() for k in query_params.keys()}:
        query_params["sslmode"] = ["require"]
        nova_query = urllib.parse.urlencode(query_params, doseq=True)
        url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, nova_query, parsed.fragment))

    aviso = ""
    if host_low.startswith("db.") and host_low.endswith(".supabase.co"):
        aviso = "Você está usando o endereço direto (IPv6). Se houver falha de rede, troque pela string 'Session pooler' (porta 5432, *.pooler.supabase.com) em Supabase → Connect."

    return url, usa_tx_pooler, eh_psycopg2, aviso


def _diagnosticar_erro_banco(exc, aviso_url=""):
    """Traduz erros técnicos do PostgreSQL/Supabase em diagnóstico prático em Português."""
    raw = str(exc or "")
    low = raw.lower()
    resumo_seguro = _mascarar_credenciais_erro(raw)

    if any(k in low for k in ("password authentication failed", "auth failed", "authentication failed")):
        return (
            "Senha do banco de dados incorreta nos Secrets",
            "A senha configurada em `DATABASE_URL` não confere com a senha atual do projeto no Supabase (ou contém símbolos especiais como `@`, `#`, `?` sem codificação).",
            "Abra **Supabase → Project Settings → Database** (ou redefina a senha para apenas letras e números), depois atualize `DATABASE_URL` em **Manage app → ⋮ → Settings → Secrets** e clique em **Save**.",
            resumo_seguro,
        )
    if any(k in low for k in ("tenant or user not found", "no such host", "could not translate host", "name or service not known", "nodename nor servname", "temporary failure in name resolution")):
        return (
            "Banco Supabase pausado ou endereço DATABASE_URL desatualizado",
            "O servidor não localizou o projeto/usuário do Supabase. No plano Free, o Supabase pausa projetos após 1 semana sem uso (e o usuário do pooler precisa estar no formato `postgres.<REF>`).",
            "1) Acesse o **Painel do Supabase** e, se o projeto estiver **Paused**, clique em **Resume project** (aguarde ~1 a 2 min).  \n2) Se já estiver ativo, clique em **Connect → Session pooler**, copie a string nova e atualize `DATABASE_URL` nos **Secrets**.",
            resumo_seguro,
        )
    if any(k in low for k in ("network is unreachable", "cannot assign requested address", "address family", "ipv6")):
        return (
            "Conexão direta IPv6 incompatível com o Streamlit Cloud",
            "A string atual aponta para o endereço direto (`db.<ref>.supabase.co`), que usa IPv6 e costuma falhar no Streamlit Cloud.",
            "No **Supabase → Connect**, selecione **Session pooler** (porta `5432`, host `*.pooler.supabase.com` — IPv4), copie a URI e substitua `DATABASE_URL` em **Manage app → ⋮ → Settings → Secrets**.",
            resumo_seguro,
        )
    if any(k in low for k in ("max clients", "too many connections", "emaxconn")):
        return (
            "Limite de conexões simultâneas do Supabase atingido",
            "Muitas abas ou reinicializações abriram conexões ao mesmo tempo no plano Nano/Free.",
            "Aguarde cerca de 20 segundos e clique em **🔄 Testar Conexão Novamente** abaixo (esta versão v48 já reduz o pool automaticamente para evitar esse problema).",
            resumo_seguro,
        )
    if any(k in low for k in ("ssl", "certificate", "tls")):
        return (
            "Falha de SSL na conexão com o Supabase",
            "A negociação segura TLS/SSL com o banco foi recusada ou está sem `sslmode=require`.",
            "Confira em **Supabase → Connect → Session pooler** a string atualizada (certifique-se de que não há espaços extras em `DATABASE_URL`) e salve nos **Secrets**.",
            resumo_seguro,
        )
    if any(k in low for k in ("timeout", "timed out", "connection refused", "server closed the connection")):
        return (
            "O banco de dados no Supabase não respondeu",
            "Normalmente ocorre quando o projeto foi pausado por inatividade ou ainda está acordando após ser reativado.",
            "Abra o **Painel do Supabase**, confirme se o status está **Active** (se estiver **Paused**, clique em **Resume project**), aguarde ~1 minuto e clique em **🔄 Testar Conexão Novamente**.",
            resumo_seguro,
        )
    det_extra = f"\n\n💡 **Dica:** {aviso_url}" if aviso_url else ""
    return (
        "Não foi possível conectar ao banco de dados (Supabase)",
        "O Streamlit Cloud não conseguiu abrir a conexão PostgreSQL usando a `DATABASE_URL` configurada." + det_extra,
        "1) Abra o **Painel do Supabase** e clique em **Resume project** se estiver pausado.  \n2) Se continuar, em **Supabase → Connect → Session pooler**, copie a nova URI e cole em `DATABASE_URL` nos **Secrets** do Streamlit.",
        resumo_seguro,
    )


def _exibir_painel_erro_banco(exc, aviso_url=""):
    """Mostra diagnóstico limpo na tela (sem expor senha) com botões práticos para resolver."""
    titulo, explicacao, acao, resumo_seguro = _diagnosticar_erro_banco(exc, aviso_url=aviso_url)
    st.error(f"### 🔌 {titulo}\n\n{explicacao}\n\n**Como resolver agora:**\n{acao}")

    c_btn1, c_btn2 = st.columns(2)
    if c_btn1.button("🔄 Testar Conexão Novamente", type="primary", use_container_width=True, key="btn_retry_db_conn"):
        st.cache_resource.clear()
        st.session_state.pop("_usuarios_sincronizados", None)
        st.session_state.pop("_db_erro_startup", None)
        st.rerun()
    c_btn2.link_button("🌐 Abrir Painel do Supabase", "https://supabase.com/dashboard/projects", use_container_width=True)

    with st.expander("🔍 Ver detalhe técnico (sem senha)", expanded=False):
        st.code(f"{type(exc).__name__}: {resumo_seguro[:600]}", language="text")


def _executar_migracoes_schema(eng):
    """Executa migrações idempotentes (ALTER/CREATE IF NOT EXISTS) ao abrir o sistema."""
    with eng.begin() as conn:
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS parecer_agencia TEXT DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS banco_municipio VARCHAR(120) DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS valor_cheio_os NUMERIC(15,2) DEFAULT 0"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS desconto_faixa NUMERIC(15,2) DEFAULT 0"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS desconto_extra NUMERIC(15,2) DEFAULT 0"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS atualizado_em TIMESTAMP DEFAULT NOW()"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS atualizado_por VARCHAR(180) DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS status_proposta VARCHAR(30) DEFAULT 'EM ANDAMENTO'"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS data_baixa DATE"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS historico_pagamento JSONB DEFAULT '[]'::jsonb"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS recibo_anexado JSONB DEFAULT '{}'::jsonb"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS senha_gov_br VARCHAR(180) DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS observacoes_internas TEXT DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS garantia_real_tipo VARCHAR(150) DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS garantia_real_imovel VARCHAR(200) DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS garantia_real_matricula VARCHAR(120) DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS descricao_acrescimos TEXT DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS glebas_kml JSONB DEFAULT '[]'::jsonb"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS geo_anexo JSONB DEFAULT '{}'::jsonb"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS numero_car VARCHAR(80) DEFAULT ''"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS bancos_adicionais JSONB DEFAULT '[]'::jsonb"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS analise_enquadramento JSONB DEFAULT '{}'::jsonb"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS ultima_impressao_envio TIMESTAMP"))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS proposta_documentos (
                id SERIAL PRIMARY KEY,
                proposta_id INTEGER NOT NULL REFERENCES propostas(id) ON DELETE CASCADE,
                categoria VARCHAR(40) NOT NULL DEFAULT 'OUTROS',
                tipo_documento VARCHAR(140) NOT NULL,
                nome_arquivo VARCHAR(255) NOT NULL,
                mime_type VARCHAR(120) NOT NULL DEFAULT 'application/pdf',
                tamanho_bytes INTEGER NOT NULL DEFAULT 0,
                conteudo_bytes BYTEA NOT NULL,
                data_emissao DATE,
                data_validade DATE,
                status_analise VARCHAR(30) NOT NULL DEFAULT 'PENDENTE',
                analise_ia JSONB NOT NULL DEFAULT '{}'::jsonb,
                observacao TEXT DEFAULT '',
                enviado_por VARCHAR(180) DEFAULT '',
                enviado_em TIMESTAMP DEFAULT NOW()
            )
        """))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_proposta_docs_pid ON proposta_documentos (proposta_id)"))
        conn.execute(text("ALTER TABLE propostas ADD COLUMN IF NOT EXISTS sede_regularize VARCHAR(80) DEFAULT 'MATRIZ — DIVINO (MG)'"))
        conn.execute(text("UPDATE propostas SET sede_regularize = 'MATRIZ — DIVINO (MG)' WHERE COALESCE(sede_regularize, '') = ''"))
        conn.execute(text("UPDATE propostas SET status_proposta = 'EM ANDAMENTO' WHERE COALESCE(status_proposta, '') = ''"))
        conn.execute(text("UPDATE propostas SET atualizado_em = COALESCE(atualizado_em, criado_em, NOW()) WHERE atualizado_em IS NULL"))
        conn.execute(text("UPDATE propostas SET atualizado_por = COALESCE(NULLIF(atualizado_por, ''), criado_por, '') WHERE COALESCE(atualizado_por, '') = ''"))
        conn.execute(text(
            "INSERT INTO aux_listas_gerais (categoria, valor) VALUES ('CARENCIA', 'SIM (1 ano)') "
            "ON CONFLICT (categoria, valor) DO NOTHING"
        ))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS usuarios_sistema (
                email VARCHAR(180) PRIMARY KEY,
                nome VARCHAR(180) NOT NULL DEFAULT '',
                senha_hash VARCHAR(255) NOT NULL,
                perfil VARCHAR(40) NOT NULL DEFAULT 'ATENDENTE',
                ativo BOOLEAN NOT NULL DEFAULT TRUE,
                permissoes JSONB NOT NULL DEFAULT '{}'::jsonb,
                criado_por VARCHAR(180) DEFAULT 'sistema',
                criado_em TIMESTAMP DEFAULT NOW(),
                atualizado_em TIMESTAMP DEFAULT NOW(),
                ultimo_acesso TIMESTAMP
            )
        """))
        conn.execute(text("ALTER TABLE usuarios_sistema ADD COLUMN IF NOT EXISTS ultimo_acesso TIMESTAMP"))
        conn.execute(text("ALTER TABLE usuarios_sistema ADD COLUMN IF NOT EXISTS sede_unidade VARCHAR(80) DEFAULT 'MATRIZ — DIVINO (MG)'"))
        conn.execute(text("UPDATE usuarios_sistema SET sede_unidade = 'MATRIZ — DIVINO (MG)' WHERE COALESCE(sede_unidade, '') = ''"))
        conn.execute(text("ALTER TABLE clientes ADD COLUMN IF NOT EXISTS sede_unidade VARCHAR(80) DEFAULT 'MATRIZ — DIVINO (MG)'"))
        conn.execute(text("""
            UPDATE clientes c
            SET sede_unidade = COALESCE(
                (
                    SELECT COALESCE(NULLIF(p.sede_regularize, ''), 'MATRIZ — DIVINO (MG)')
                    FROM propostas p
                    WHERE p.cliente_cpf_cnpj = c.cpf_cnpj
                    ORDER BY p.id DESC
                    LIMIT 1
                ),
                'MATRIZ — DIVINO (MG)'
            )
            WHERE COALESCE(c.sede_unidade, '') = ''
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS configuracoes_sistema (
                chave VARCHAR(100) PRIMARY KEY,
                valor JSONB NOT NULL DEFAULT '{}'::jsonb,
                atualizado_por VARCHAR(180) DEFAULT 'sistema',
                atualizado_em TIMESTAMP DEFAULT NOW()
            )
        """))
        conn.execute(text("ALTER TABLE usuarios_sistema ADD COLUMN IF NOT EXISTS senha_cofre TEXT DEFAULT ''"))
        conn.execute(text("ALTER TABLE usuarios_sistema ADD COLUMN IF NOT EXISTS senha_alterada_em TIMESTAMP"))
        conn.execute(text("ALTER TABLE usuarios_sistema ADD COLUMN IF NOT EXISTS senha_alterada_por VARCHAR(180) DEFAULT ''"))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS historico_senhas_cofre (
                id SERIAL PRIMARY KEY,
                usuario_email VARCHAR(180) NOT NULL,
                usuario_nome VARCHAR(180) DEFAULT '',
                senha_cofre TEXT NOT NULL,
                alterado_por VARCHAR(180) NOT NULL,
                origem VARCHAR(80) DEFAULT 'Alteração de senha',
                alterado_em TIMESTAMP DEFAULT NOW()
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS auditoria_sistema (
                id SERIAL PRIMARY KEY,
                data_hora TIMESTAMP DEFAULT NOW(),
                usuario_email VARCHAR(180) NOT NULL,
                acao VARCHAR(120) NOT NULL,
                detalhes TEXT DEFAULT ''
            )
        """))


@st.cache_resource
def conectar_banco():
    """Conecta ao PostgreSQL usando a variável DATABASE_URL salva nos Secrets."""
    if "DATABASE_URL" not in st.secrets:
        return None, "MISSING_SECRET", ""

    url, usa_tx_pooler, eh_psycopg2, aviso_url = _normalizar_url_postgres(st.secrets["DATABASE_URL"])
    if not url:
        return None, ValueError(aviso_url or "DATABASE_URL vazia."), aviso_url

    connect_args = {"connect_timeout": 15}
    if not eh_psycopg2:
        # Evita erros de prepared statements com Supabase Transaction Pooler (Supavisor) e psycopg v3
        connect_args["prepare_threshold"] = None

    try:
        if usa_tx_pooler:
            eng = create_engine(
                url,
                poolclass=NullPool,
                connect_args=connect_args,
            )
        else:
            eng = create_engine(
                url,
                pool_pre_ping=True,
                pool_size=2,
                max_overflow=3,
                pool_recycle=300,
                connect_args=connect_args,
            )
    except Exception as exc_eng:
        return None, exc_eng, aviso_url

    return eng, None, aviso_url


engine, _erro_init_engine, _aviso_url_banco = conectar_banco()
if _erro_init_engine == "MISSING_SECRET":
    st.error(
        "❌ Configuração pendente: 'DATABASE_URL' não foi encontrada nos Segredos (Secrets).\n"
        "Acesse **Manage app → ⋮ → Settings → Secrets** e cole o link do Supabase."
    )
    st.stop()
if engine is None:
    _exibir_painel_erro_banco(_erro_init_engine, aviso_url=_aviso_url_banco)
    st.stop()


# ============================================================================
# 3. SEGURANÇA, ADMIN MASTER, USUÁRIOS E AUTORIZAÇÕES POR SENHA
# ============================================================================
def gerar_hash_senha(senha_plana):
    """Gera hash seguro (PBKDF2-HMAC-SHA256 com salt aleatório) para salvar senhas no banco."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", str(senha_plana).encode("utf-8"), salt.encode("utf-8"), 120000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verificar_senha_hash(senha_plana, hash_salvo):
    """Confere a senha digitada contra o hash salvo no banco de dados."""
    if not hash_salvo or not senha_plana:
        return False
    partes = str(hash_salvo).split("$")
    if len(partes) != 3 or partes[0] != "pbkdf2_sha256":
        return hmac.compare_digest(str(senha_plana), str(hash_salvo))
    _, salt, hex_esperado = partes
    dk = hashlib.pbkdf2_hmac("sha256", str(senha_plana).encode("utf-8"), salt.encode("utf-8"), 120000)
    return hmac.compare_digest(dk.hex(), hex_esperado)


def _derivar_chave_cofre_de_segredo(segredo):
    """Deriva chave AES/HMAC de 256 bits a partir de uma string de segredo."""
    return hashlib.sha256(f"REGULARIZE_COFRE_V20::{segredo}".encode("utf-8")).digest()


def _gerar_variacoes_database_url(url_bruta):
    """
    Gera variações equivalentes da mesma DATABASE_URL (porta 5432/6543, com/sem sslmode=require,
    esquemas postgresql/postgresql+psycopg2/postgresql+psycopg/postgres e aws-0/aws-1)
    para que o Cofre de Senhas continue legível mesmo após ajustes de conexão do Supabase.
    """
    raw = str(url_bruta or "")
    if not raw.strip():
        return []
    candidatas = []
    vistas = set()

    def _add(v):
        if v and v not in vistas:
            vistas.add(v)
            candidatas.append(v)

    limpa = raw.strip().strip('"').strip("'")
    _add(raw)
    _add(raw.strip())
    _add(limpa)

    try:
        p = urllib.parse.urlsplit(limpa)
        if not p.hostname:
            return candidatas
        esquemas = []
        for sq in (p.scheme, "postgresql", "postgresql+psycopg2", "postgresql+psycopg", "postgres"):
            if sq and sq not in esquemas:
                esquemas.append(sq)

        hosts = [p.hostname]
        if p.hostname.startswith("aws-1-") and p.hostname.endswith(".pooler.supabase.com"):
            hosts.append("aws-0-" + p.hostname[len("aws-1-"):])
        elif p.hostname.startswith("aws-0-") and p.hostname.endswith(".pooler.supabase.com"):
            hosts.append("aws-1-" + p.hostname[len("aws-0-"):])
        if p.username and p.username.startswith("postgres.") and "." in p.username:
            ref_proj = p.username.split(".", 1)[1]
            if ref_proj:
                hosts.append(f"db.{ref_proj}.supabase.co")

        portas = []
        for pt in (p.port, 6543, 5432):
            if pt and pt not in portas:
                portas.append(pt)

        queries = []
        for qs in (p.query, "", "sslmode=require"):
            if qs not in queries:
                queries.append(qs)

        userinfo = ""
        if p.username is not None:
            userinfo = p.username
            if p.password is not None:
                userinfo += f":{p.password}"
            userinfo += "@"

        caminho = p.path or "/postgres"
        for sq in esquemas:
            for h in hosts:
                # Para o endereço direto db.<ref>.supabase.co o usuário costuma ser apenas "postgres"
                userinfos_h = [userinfo]
                if h.startswith("db.") and p.username and p.username.startswith("postgres.") and p.password is not None:
                    userinfos_h.append(f"postgres:{p.password}@")
                for ui in userinfos_h:
                    for pt in portas:
                        netloc = f"{ui}{h}:{pt}"
                        for qs in queries:
                            _add(urllib.parse.urlunsplit((sq, netloc, caminho, qs, "")))
    except Exception:
        pass
    return candidatas


def _obter_chave_cofre():
    """Deriva chave principal de 256 bits para o Cofre de Senhas a partir dos Secrets (nunca fica no banco)."""
    segredo = (
        st.secrets.get("CHAVE_COFRE_SENHAS")
        or st.secrets.get("DATABASE_URL")
        or "regularize_cofre_padrao"
    )
    return _derivar_chave_cofre_de_segredo(segredo)


def _obter_chaves_cofre_candidatas(segredos_extras=None):
    """
    Retorna lista de chaves candidatas (chave atual primeiro, depois variações de porta/protocolo
    da DATABASE_URL e eventuais chaves antigas) para recuperar automaticamente senhas gravadas
    antes de ajustes na string de conexão do Supabase.
    """
    chaves = []
    vistas = set()

    def _add_seg(seg):
        if not seg:
            return
        k = _derivar_chave_cofre_de_segredo(seg)
        if k not in vistas:
            vistas.add(k)
            chaves.append(k)

    # 1. Chave principal atual (sempre primeiro)
    mk_atual = _obter_chave_cofre()
    vistas.add(mk_atual)
    chaves.append(mk_atual)

    # 2. Segredos explícitos extras (ex.: tela de recuperação do Admin Master)
    for ex in (segredos_extras or []):
        ex_s = str(ex or "").strip()
        if ex_s:
            _add_seg(ex_s)
            for v_ex in _gerar_variacoes_database_url(ex_s):
                _add_seg(v_ex)

    # 3. Chaves antigas opcionais configuradas nos Secrets
    for nome_sec in ("CHAVE_COFRE_ANTIGA", "DATABASE_URL_ANTIGA", "CHAVE_COFRE_SENHAS"):
        val_s = st.secrets.get(nome_sec)
        if val_s:
            _add_seg(val_s)
            for v_s in _gerar_variacoes_database_url(val_s):
                _add_seg(v_s)

    # 4. Todas as variações equivalentes da DATABASE_URL atual (6543/5432, psycopg2, sslmode, etc.)
    db_url_sec = st.secrets.get("DATABASE_URL")
    if db_url_sec:
        for v_db in _gerar_variacoes_database_url(db_url_sec):
            _add_seg(v_db)

    # 5. Fallback padrão
    _add_seg("regularize_cofre_padrao")
    return chaves


def _keystream_sha256(enc_key, tamanho):
    """Gera fluxo pseudoaleatório via SHA-256 em modo contador."""
    out = bytearray()
    contador = 0
    while len(out) < tamanho:
        bloco = hashlib.sha256(enc_key + contador.to_bytes(4, "big")).digest()
        out.extend(bloco)
        contador += 1
    return bytes(out[:tamanho])


def criptografar_senha_cofre(senha_plana, chave_mestra=None):
    """
    Criptografa a senha com Encrypt-then-MAC (nonce aleatório 128 bits + HMAC-SHA256)
    para armazenamento seguro no PostgreSQL, legível apenas pelo ADMIN MASTER.
    """
    if not senha_plana:
        return ""
    mk = chave_mestra if chave_mestra is not None else _obter_chave_cofre()
    nonce = secrets.token_bytes(16)
    enc_key = hmac.new(mk, b"enc:" + nonce, hashlib.sha256).digest()
    mac_key = hmac.new(mk, b"mac:" + nonce, hashlib.sha256).digest()
    dados = str(senha_plana).encode("utf-8")
    ks = _keystream_sha256(enc_key, len(dados))
    cifrado = bytes(a ^ b for a, b in zip(dados, ks))
    tag = hmac.new(mac_key, nonce + cifrado, hashlib.sha256).digest()
    token = base64.urlsafe_b64encode(nonce + tag + cifrado).decode("ascii")
    return f"cofre_v1${token}"


def _descriptografar_token_com_chave(token_cofre, mk):
    """Tenta descriptografar um token cofre_v1 com uma única chave de 256 bits."""
    if not token_cofre or not str(token_cofre).startswith("cofre_v1$"):
        return None
    try:
        raw = base64.urlsafe_b64decode(str(token_cofre)[len("cofre_v1$"):].encode("ascii"))
        if len(raw) < 48:
            return None
        nonce = raw[:16]
        tag = raw[16:48]
        cifrado = raw[48:]
        enc_key = hmac.new(mk, b"enc:" + nonce, hashlib.sha256).digest()
        mac_key = hmac.new(mk, b"mac:" + nonce, hashlib.sha256).digest()
        tag_esperada = hmac.new(mac_key, nonce + cifrado, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, tag_esperada):
            return None
        ks = _keystream_sha256(enc_key, len(cifrado))
        dados = bytes(a ^ b for a, b in zip(cifrado, ks))
        return dados.decode("utf-8")
    except Exception:
        return None


def descriptografar_senha_cofre(token_cofre, chave_mestra=None, segredos_extras=None):
    """
    Descriptografa uma senha do Cofre validando integridade HMAC-SHA256.
    Se a chave principal falhar (ex.: ajuste na porta 6543->5432 ou sslmode da DATABASE_URL),
    testa automaticamente as variações compatíveis da DATABASE_URL dos Secrets.
    """
    if not token_cofre or not str(token_cofre).startswith("cofre_v1$"):
        return None
    if chave_mestra is not None:
        return _descriptografar_token_com_chave(token_cofre, chave_mestra)
    for mk in _obter_chaves_cofre_candidatas(segredos_extras=segredos_extras):
        res = _descriptografar_token_com_chave(token_cofre, mk)
        if res is not None:
            return res
    return None


def _token_cofre_usa_chave_atual(token_cofre):
    """Retorna True se o token já está criptografado com a chave principal atual."""
    if not token_cofre or not str(token_cofre).startswith("cofre_v1$"):
        return False
    return _descriptografar_token_com_chave(token_cofre, _obter_chave_cofre()) is not None


def descriptografar_senha_cofre_master(token_cofre, segredos_extras=None):
    """
    TRAVA DE SEGURANÇA: somente o ADMIN MASTER logado (regularizesulmg@gmail.com)
    consegue descriptografar senhas do cofre.
    """
    email_logado = str(st.session_state.get("usuario_logado") or "").strip().lower()
    if not eh_admin_master(email_logado):
        return None
    return descriptografar_senha_cofre(token_cofre, segredos_extras=segredos_extras)


def recriptografar_cofre_banco(segredos_extras=None):
    """
    Re-criptografa todos os registros recuperáveis do Cofre (usuários, histórico e API Gemini)
    usando a chave principal atual, corrigindo registros gravados sob versões anteriores da DATABASE_URL.
    """
    qtd_u = 0
    qtd_h = 0
    qtd_g = 0
    mk_atual = _obter_chave_cofre()
    with engine.begin() as conn:
        rows_u = conn.execute(
            text("SELECT email, COALESCE(senha_cofre, '') AS senha_cofre FROM usuarios_sistema WHERE COALESCE(senha_cofre, '') <> ''")
        ).mappings().all()
        for ru in rows_u:
            tok = ru["senha_cofre"]
            if _descriptografar_token_com_chave(tok, mk_atual) is not None:
                continue
            dec = descriptografar_senha_cofre(tok, segredos_extras=segredos_extras)
            if dec is not None:
                novo_tok = criptografar_senha_cofre(dec, chave_mestra=mk_atual)
                conn.execute(
                    text("UPDATE usuarios_sistema SET senha_cofre = :sc WHERE LOWER(email) = :e"),
                    {"sc": novo_tok, "e": str(ru["email"]).strip().lower()},
                )
                qtd_u += 1

        rows_h = conn.execute(
            text("SELECT id, COALESCE(senha_cofre, '') AS senha_cofre FROM historico_senhas_cofre WHERE COALESCE(senha_cofre, '') <> ''")
        ).mappings().all()
        for rh in rows_h:
            tok = rh["senha_cofre"]
            if _descriptografar_token_com_chave(tok, mk_atual) is not None:
                continue
            dec = descriptografar_senha_cofre(tok, segredos_extras=segredos_extras)
            if dec is not None:
                novo_tok = criptografar_senha_cofre(dec, chave_mestra=mk_atual)
                conn.execute(
                    text("UPDATE historico_senhas_cofre SET senha_cofre = :sc WHERE id = :id"),
                    {"sc": novo_tok, "id": int(rh["id"])},
                )
                qtd_h += 1

        row_g = conn.execute(
            text("SELECT valor FROM configuracoes_sistema WHERE chave = 'gemini_api_key_cofre'")
        ).mappings().first()
        if row_g and isinstance(row_g["valor"], dict):
            tok_g = str(row_g["valor"].get("token") or "").strip()
            if tok_g and _descriptografar_token_com_chave(tok_g, mk_atual) is None:
                dec_g = descriptografar_senha_cofre(tok_g, segredos_extras=segredos_extras)
                if dec_g is not None:
                    novo_tok_g = criptografar_senha_cofre(dec_g, chave_mestra=mk_atual)
                    conn.execute(
                        text("""
                            UPDATE configuracoes_sistema
                            SET valor = CAST(:v AS jsonb), atualizado_em = NOW()
                            WHERE chave = 'gemini_api_key_cofre'
                        """),
                        {"v": json.dumps({"token": novo_tok_g}, ensure_ascii=False)},
                    )
                    qtd_g += 1
    if qtd_g:
        carregar_configuracoes_sistema.clear()
    return qtd_u, qtd_h, qtd_g


def registrar_senha_no_cofre(conn, email_usuario, nome_usuario, senha_plana, alterado_por, origem="Alteração de senha"):
    """
    Salva a nova senha criptografada na ficha do usuário e no histórico do Cofre do Admin Master.
    """
    if not senha_plana:
        return
    token = criptografar_senha_cofre(senha_plana)
    email_norm = str(email_usuario or "").strip().lower()
    autor_norm = str(alterado_por or "sistema").strip().lower()
    conn.execute(
        text("""
            UPDATE usuarios_sistema
            SET senha_cofre = :sc,
                senha_alterada_em = NOW(),
                senha_alterada_por = :ap
            WHERE LOWER(email) = :e
        """),
        {"sc": token, "ap": autor_norm, "e": email_norm},
    )
    conn.execute(
        text("""
            INSERT INTO historico_senhas_cofre (
                usuario_email, usuario_nome, senha_cofre, alterado_por, origem, alterado_em
            ) VALUES (
                :e, :n, :sc, :ap, :orig, NOW()
            )
        """),
        {
            "e": email_norm,
            "n": str(nome_usuario or "").strip(),
            "sc": token,
            "ap": autor_norm,
            "orig": str(origem or "Alteração de senha")[:80],
        },
    )


def obter_admins_master():
    """Retorna os e-mails de Administradores Master (config.py + Secrets opcional)."""
    admins = {e.strip().lower() for e in ADMIN_MASTER_EMAILS}
    for chave_sec in ("ADMIN_MASTER_EMAILS",):
        extras = st.secrets.get(chave_sec, [])
        if isinstance(extras, str):
            admins.update(x.strip().lower() for x in extras.split(",") if x.strip())
        elif isinstance(extras, (list, tuple)):
            admins.update(str(x).strip().lower() for x in extras if str(x).strip())
    return admins


def eh_admin_master(email):
    """Verifica se o e-mail informado é um Administrador Master protegido."""
    return str(email or "").strip().lower() in obter_admins_master()


def sincronizar_usuarios_iniciais():
    """
    1. Importa automaticamente os usuários dos Secrets para a tabela usuarios_sistema
       (sem sobrescrever usuários já configurados no banco).
    2. Garante que o e-mail de ADMIN MASTER (regularizesulmg@gmail.com)
       esteja sempre promovido como ADMIN
       ativo com 100% das permissões, mesmo que já existissem antes como ATENDENTE!
    """
    admins_master = obter_admins_master()
    usuarios_secrets = dict(st.secrets.get("usuarios", {}))
    perms_admin_json = json.dumps(PERFIS_AUTORIZACAO["ADMIN"]["permissoes"], ensure_ascii=False)

    try:
        with engine.begin() as conn:
            # 1. Insere quem ainda não estava na tabela
            for email_raw, senha_raw in usuarios_secrets.items():
                email = str(email_raw).strip().lower()
                if not email:
                    continue
                eh_adm = email in admins_master
                perfil = "ADMIN" if eh_adm else "ATENDENTE"
                perms = dict(PERFIS_AUTORIZACAO[perfil]["permissoes"])
                nome_padrao = email.split("@")[0].replace(".", " ").title()
                token_cofre_ini = criptografar_senha_cofre(str(senha_raw))
                res_ins = conn.execute(
                    text("""
                        INSERT INTO usuarios_sistema (
                            email, nome, senha_hash, senha_cofre, senha_alterada_em, senha_alterada_por,
                            perfil, ativo, permissoes, criado_por
                        )
                        VALUES (
                            :email, :nome, :shash, :scofre, NOW(), 'migracao_secrets',
                            :perfil, TRUE, CAST(:perms AS jsonb), 'migracao_secrets'
                        )
                        ON CONFLICT (email) DO NOTHING
                        RETURNING email
                    """),
                    {
                        "email": email,
                        "nome": nome_padrao,
                        "shash": gerar_hash_senha(str(senha_raw)),
                        "scofre": token_cofre_ini,
                        "perfil": perfil,
                        "perms": json.dumps(perms, ensure_ascii=False),
                    },
                ).first()
                if res_ins:
                    conn.execute(
                        text("""
                            INSERT INTO historico_senhas_cofre (
                                usuario_email, usuario_nome, senha_cofre, alterado_por, origem, alterado_em
                            ) VALUES (:e, :n, :sc, 'migracao_secrets', 'Cadastro inicial (Secrets)', NOW())
                        """),
                        {"e": email, "n": nome_padrao, "sc": token_cofre_ini},
                    )
                else:
                    # Se o usuário já existia antes da v20 sem cofre e ainda usa a senha dos Secrets, registra no cofre
                    row_ex = conn.execute(
                        text("""
                            SELECT nome, senha_hash, COALESCE(senha_cofre, '') AS senha_cofre
                            FROM usuarios_sistema
                            WHERE LOWER(email) = :e
                        """),
                        {"e": email},
                    ).mappings().first()
                    if row_ex and not row_ex["senha_cofre"] and verificar_senha_hash(str(senha_raw), row_ex["senha_hash"]):
                        conn.execute(
                            text("""
                                UPDATE usuarios_sistema
                                SET senha_cofre = :sc,
                                    senha_alterada_em = COALESCE(senha_alterada_em, NOW()),
                                    senha_alterada_por = CASE WHEN COALESCE(senha_alterada_por, '') = '' THEN 'migracao_secrets' ELSE senha_alterada_por END
                                WHERE LOWER(email) = :e
                            """),
                            {"sc": token_cofre_ini, "e": email},
                        )

            # 2. Promove automaticamente o Admin Master já existente no banco (regularizesulmg@gmail.com)
            for email_master in admins_master:
                conn.execute(
                    text("""
                        UPDATE usuarios_sistema
                        SET perfil = 'ADMIN',
                            ativo = TRUE,
                            permissoes = CAST(:perms AS jsonb),
                            atualizado_em = NOW()
                        WHERE LOWER(email) = :e
                          AND (perfil <> 'ADMIN' OR ativo = FALSE OR COALESCE((permissoes->>'gerenciar_usuarios')::boolean, FALSE) = FALSE)
                    """),
                    {"perms": perms_admin_json, "e": email_master},
                )
    except Exception:
        pass


def normalizar_sede_unidade(sede_valor):
    """Garante uma chave válida de SEDES_REGULARIZE (padrão: Matriz — Divino)."""
    sv = str(sede_valor or "").strip()
    if sv in SEDES_REGULARIZE:
        return sv
    return "MATRIZ — DIVINO (MG)"


def carregar_usuario_db(email):
    """Busca dados, unidade/sede e autorizações atualizadas do usuário no PostgreSQL."""
    e_norm = str(email or "").strip().lower()
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT email, nome, senha_hash, COALESCE(senha_cofre, '') AS senha_cofre,
                       perfil, ativo, permissoes,
                       COALESCE(NULLIF(sede_unidade, ''), 'MATRIZ — DIVINO (MG)') AS sede_unidade
                FROM usuarios_sistema
                WHERE LOWER(email) = :e
            """),
            {"e": e_norm},
        ).mappings().first()
    if not row:
        return None
    eh_master = eh_admin_master(row["email"])
    perfil_efetivo = "ADMIN" if eh_master else row["perfil"]
    if eh_master or perfil_efetivo == "ADMIN":
        perms = dict(PERFIS_AUTORIZACAO["ADMIN"]["permissoes"])
    else:
        perms = dict(PERFIS_AUTORIZACAO.get(perfil_efetivo, PERFIS_AUTORIZACAO["ATENDENTE"])["permissoes"])
        if isinstance(row["permissoes"], dict):
            perms.update({k: bool(v) for k, v in row["permissoes"].items()})
    return {
        "email": row["email"].strip().lower(),
        "nome": row["nome"] or row["email"].split("@")[0].title(),
        "senha_hash": row["senha_hash"],
        "senha_cofre": row.get("senha_cofre") or "",
        "perfil": perfil_efetivo,
        "eh_master": eh_master,
        "ativo": True if eh_master else bool(row["ativo"]),
        "permissoes": perms,
        "sede_unidade": normalizar_sede_unidade(row.get("sede_unidade")),
    }


def registrar_atividade_usuario(email, forcar=False):
    """Atualiza o horário de último acesso do usuário no banco (a cada 2 min ou no login)."""
    e_norm = str(email or "").strip().lower()
    if not e_norm:
        return
    agora_ts = datetime.now(timezone.utc).timestamp()
    ultimo_reg = float(st.session_state.get("_ultimo_ping_usuario_ts") or 0.0)
    if (not forcar) and (agora_ts - ultimo_reg < 120):
        return
    try:
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE usuarios_sistema SET ultimo_acesso = NOW() WHERE LOWER(email) = :e"),
                {"e": e_norm},
            )
        st.session_state["_ultimo_ping_usuario_ts"] = agora_ts
    except Exception:
        pass


def limpar_cache_form_admin_usuario(email_alvo):
    """Remove chaves temporárias do formulário de edição de um usuário após salvar/alternar status."""
    alvo = str(email_alvo or "").strip().lower()
    for k in list(st.session_state.keys()):
        if alvo and alvo in k and (k.startswith("adm_ed_") or k.startswith("adm_edit_perf_")):
            del st.session_state[k]


def alternar_status_usuario_db(email_alvo, novo_status_ativo):
    """Ativa ou desativa um usuário diretamente no PostgreSQL (protegendo Admin Master e o próprio admin)."""
    e_norm = str(email_alvo or "").strip().lower()
    if eh_admin_master(e_norm):
        return False, "👑 Contas Admin Master não podem ser desativadas."
    if e_norm == str(st.session_state.get("usuario_logado") or "").strip().lower() and not novo_status_ativo:
        return False, "⛔ Você não pode desativar o seu próprio usuário enquanto está logado."
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE usuarios_sistema
                SET ativo = :at, atualizado_em = NOW()
                WHERE LOWER(email) = :e
            """),
            {"at": bool(novo_status_ativo), "e": e_norm},
        )
    limpar_cache_form_admin_usuario(e_norm)
    status_txt = "ATIVADO ✅" if novo_status_ativo else "DESATIVADO ⛔"
    registrar_auditoria("STATUS_USUARIO", f"{e_norm} -> {status_txt}")
    return True, f"Usuário {e_norm} foi {status_txt} com sucesso!"


def registrar_auditoria(acao, detalhes="", email_usuario=None):
    """Registra eventos administrativos e alterações de configuração no PostgreSQL."""
    try:
        u = str(email_usuario or st.session_state.get("usuario_logado") or "sistema").strip().lower()
        with engine.begin() as conn:
            conn.execute(
                text("""
                    INSERT INTO auditoria_sistema (usuario_email, acao, detalhes)
                    VALUES (:u, :a, :d)
                """),
                {"u": u, "a": str(acao)[:120], "d": str(detalhes or "")},
            )
    except Exception:
        pass


def validar_senha_admin_master(senha_digitada):
    """
    Validação ESTRITA do ADMIN MASTER:
    Aceita APENAS a senha de uma conta listada em ADMIN_MASTER_EMAILS (ou SENHA_ADMIN_MASTER
    nos Secrets). Senhas de usuários com perfil ADMIN comum são REJEITADAS aqui!
    """
    if not senha_digitada:
        return False

    # 1. Senha mestra exclusiva opcional nos Secrets (SENHA_ADMIN_MASTER = "...")
    senha_master_sec = st.secrets.get("SENHA_ADMIN_MASTER", "")
    if senha_master_sec and hmac.compare_digest(str(senha_digitada), str(senha_master_sec)):
        return True

    admins_master = obter_admins_master()
    if not admins_master:
        return False

    # 2. Senha de um Admin Master ativo salvo na tabela usuarios_sistema
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT email, senha_hash FROM usuarios_sistema WHERE ativo = TRUE")
            ).mappings().all()
        for r in rows:
            if str(r["email"]).strip().lower() in admins_master:
                if verificar_senha_hash(senha_digitada, r["senha_hash"]):
                    return True
    except Exception:
        pass

    # 3. Fallback: senha de um Admin Master nos Secrets [usuarios]
    usuarios_secrets = {k.strip().lower(): str(v) for k, v in dict(st.secrets.get("usuarios", {})).items()}
    for e_adm in admins_master:
        if e_adm in usuarios_secrets and hmac.compare_digest(str(senha_digitada), usuarios_secrets[e_adm]):
            return True

    return False


@st.cache_data(ttl=60)
def carregar_configuracoes_sistema():
    """
    Carrega as configurações do sistema salvas no PostgreSQL pelo ADMIN MASTER,
    combinando com os valores padrão do config.py.
    """
    empresa_ef = dict(EMPRESA)
    sistema_ef = dict(CONFIG_SISTEMA_PADRAO)
    faixas_ef = {int(k): dict(v) for k, v in FAIXAS_HONORARIOS.items()}
    listas_custom = {"adicoes": {}, "remocoes": {}}
    servicos_custom = {}

    try:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT chave, valor FROM configuracoes_sistema")).mappings().all()
        for r in rows:
            ch = r["chave"]
            val = r["valor"] if isinstance(r["valor"], dict) else {}
            if ch == "empresa":
                for k, v in val.items():
                    if k in empresa_ef and str(v or "").strip() != "":
                        empresa_ef[k] = str(v).strip()
            elif ch == "sistema":
                for k in sistema_ef:
                    if k in val:
                        sistema_ef[k] = val[k]
            elif ch == "faixas_honorarios":
                for k_str, v_faixa in val.items():
                    try:
                        k_int = int(k_str)
                        if isinstance(v_faixa, dict):
                            faixas_ef[k_int] = dict(v_faixa)
                    except (TypeError, ValueError):
                        pass
            elif ch == "listas_custom":
                listas_custom["adicoes"] = dict(val.get("adicoes") or {})
                listas_custom["remocoes"] = dict(val.get("remocoes") or {})
            elif ch == "servicos_custom":
                servicos_custom = dict(val)
            elif ch == "gemini_api_key_cofre":
                sistema_ef["gemini_api_key_cofre"] = str(val.get("token") or "")
    except Exception:
        pass

    # Garante consistência da taxa cheia nas faixas
    taxa_cheia = float(sistema_ef.get("taxa_honorario_cheia", TAXA_HONORARIO_CHEIA))
    for k_f, info_f in faixas_ef.items():
        pct = float(info_f.get("percentual", 0.0))
        info_f["desconto_pct"] = max(0.0, round(taxa_cheia - pct, 6))

    return {
        "empresa": empresa_ef,
        "sistema": sistema_ef,
        "taxa_cheia": taxa_cheia,
        "faixas_honorarios": faixas_ef,
        "listas_custom": listas_custom,
        "servicos_custom": servicos_custom,
    }


def salvar_configuracao_sistema(chave, valor_dict, acao_log, detalhes_log=""):
    """
    Grava uma configuração do sistema no PostgreSQL.
    TRAVA DE SEGURANÇA NO BACKEND: bloqueia qualquer usuário que NÃO seja ADMIN MASTER!
    """
    email_logado = str(st.session_state.get("usuario_logado") or "").strip().lower()
    if not eh_admin_master(email_logado):
        raise PermissionError("Apenas o ADMIN MASTER tem permissão para alterar configurações do sistema.")

    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO configuracoes_sistema (chave, valor, atualizado_por, atualizado_em)
                VALUES (:ch, CAST(:val AS jsonb), :u, NOW())
                ON CONFLICT (chave) DO UPDATE SET
                    valor = EXCLUDED.valor,
                    atualizado_por = EXCLUDED.atualizado_por,
                    atualizado_em = NOW()
            """),
            {
                "ch": chave,
                "val": json.dumps(valor_dict, ensure_ascii=False),
                "u": email_logado,
            },
        )
    carregar_configuracoes_sistema.clear()
    carregar_listas_auxiliares.clear()
    registrar_auditoria(acao_log, detalhes_log, email_usuario=email_logado)


def validar_senha_admin(senha_digitada):
    """
    Confirma se a senha informada pertence a um Administrador ativo (incluindo os
    Admin Master regularizesulmg@gmail.com)
    ou à SENHA_ADMIN configurada nos Secrets.
    """
    if not senha_digitada:
        return False

    # 1. Senha mestra opcional nos Secrets (SENHA_ADMIN = "...")
    senha_mestra = st.secrets.get("SENHA_ADMIN", "")
    if senha_mestra and hmac.compare_digest(str(senha_digitada), str(senha_mestra)):
        return True

    # 2. Senha de qualquer Administrador ativo na tabela usuarios_sistema
    try:
        with engine.connect() as conn:
            admins_db = conn.execute(
                text("""
                    SELECT email, senha_hash, perfil, permissoes
                    FROM usuarios_sistema
                    WHERE ativo = TRUE
                      AND (perfil = 'ADMIN' OR COALESCE((permissoes->>'gerenciar_usuarios')::boolean, FALSE) = TRUE)
                """)
            ).mappings().all()
        for adm in admins_db:
            if verificar_senha_hash(senha_digitada, adm["senha_hash"]):
                return True
    except Exception:
        pass

    # 3. Fallback: senha de qualquer Admin Master nos Secrets
    admins_master = obter_admins_master()
    usuarios_secrets = {k.strip().lower(): str(v) for k, v in dict(st.secrets.get("usuarios", {})).items()}
    for e_adm in admins_master:
        if e_adm in usuarios_secrets and hmac.compare_digest(str(senha_digitada), usuarios_secrets[e_adm]):
            return True

    return False


def eh_admin_sistema():
    """Verdadeiro exclusivamente para ADMIN MASTER ou usuário com perfil ADMIN."""
    if eh_admin_master(st.session_state.get("usuario_logado")):
        return True
    return str(st.session_state.get("usuario_perfil") or "").strip().upper() == "ADMIN"


def eh_admin_ou_supervisor():
    """Verdadeiro exclusivamente para ADMIN MASTER, ADMIN ou SUPERVISOR."""
    if eh_admin_sistema():
        return True
    return str(st.session_state.get("usuario_perfil") or "").strip().upper() == "SUPERVISOR"


def unidade_usuario_logado():
    """Retorna a Sede / Unidade vinculada ao usuário logado."""
    return normalizar_sede_unidade(st.session_state.get("usuario_sede"))


def pode_acessar_todas_unidades():
    """
    Regra de isolamento entre unidades do escritório:
    - ADMIN MASTER, ADMIN e SUPERVISOR sempre têm acesso aos dados de TODAS as unidades.
    - Demais perfis (Atendente, Consulta, Personalizado) só acessam os dados
      da própria unidade quando 'restringir_dados_por_unidade' estiver ativo (padrão: True).
    """
    if eh_admin_ou_supervisor():
        return True
    cfg_atual_sis = globals().get("SISTEMA_ATUAL") or CONFIG_SISTEMA_PADRAO
    if not bool(cfg_atual_sis.get("restringir_dados_por_unidade", True)):
        return True
    return False


def usuario_pode_acessar_sede(sede_alvo):
    """Confere se o usuário logado tem autorização para ler/alterar dados de determinada unidade."""
    if pode_acessar_todas_unidades():
        return True
    return normalizar_sede_unidade(sede_alvo) == unidade_usuario_logado()


def tem_permissao(chave):
    """Verifica se o usuário logado possui determinada autorização."""
    if eh_admin_master(st.session_state.get("usuario_logado")):
        return True
    if st.session_state.get("usuario_perfil") == "ADMIN":
        return True
    if chave == "aplicar_desconto_os":
        if not eh_admin_ou_supervisor():
            return False
    perms = st.session_state.get("usuario_permissoes") or {}
    return bool(perms.get(chave, False))


def pode_dar_desconto_os():
    """
    Verdadeiro EXCLUSIVAMENTE para Admins (Master ou Operacional) e Supervisores.
    Atendentes e outros perfis nunca têm acesso aos campos de desconto na Ordem de Serviço.
    """
    if eh_admin_sistema():
        return True
    if str(st.session_state.get("usuario_perfil") or "").strip().upper() == "SUPERVISOR":
        perms = st.session_state.get("usuario_permissoes") or {}
        return bool(perms.get("aplicar_desconto_os", True))
    return False


def excluir_propostas_historico_db(lista_ids, apagar_clientes_orfaos=False):
    """
    Apaga uma ou mais propostas do Histórico no PostgreSQL.
    TRAVA DE SEGURANÇA NO BACKEND: permitida EXCLUSIVAMENTE para Administradores
    (ADMIN MASTER ou perfil ADMIN). Registra tudo no Log de Auditoria.
    """
    if not eh_admin_sistema():
        raise PermissionError("Apenas Administradores têm permissão para apagar dados do histórico.")

    ids_limpos = sorted({int(i) for i in (lista_ids or []) if i is not None})
    if not ids_limpos:
        return 0, 0

    clientes_afetados = set()
    resumo_auditoria = []
    qtd_propostas_apagadas = 0
    qtd_clientes_apagados = 0

    with engine.begin() as conn:
        for pid in ids_limpos:
            row_info = conn.execute(
                text("""
                    SELECT p.id, p.cliente_cpf_cnpj, COALESCE(c.nome, '') AS cliente_nome,
                           COALESCE(p.banco_destino, '') AS banco, COALESCE(p.valor_proposto, 0) AS valor
                    FROM propostas p
                    LEFT JOIN clientes c ON c.cpf_cnpj = p.cliente_cpf_cnpj
                    WHERE p.id = :pid
                """),
                {"pid": pid},
            ).mappings().first()
            if not row_info:
                continue

            conn.execute(text("DELETE FROM propostas WHERE id = :pid"), {"pid": pid})
            qtd_propostas_apagadas += 1
            cpf_r = str(row_info["cliente_cpf_cnpj"] or "").strip()
            if cpf_r:
                clientes_afetados.add(cpf_r)
            resumo_auditoria.append(
                f"#{pid} ({row_info['cliente_nome'] or cpf_r} | {row_info['banco'] or 'S/Banco'} | {fmt_moeda(row_info['valor']) or 'R$ 0,00'})"
            )

        if apagar_clientes_orfaos and clientes_afetados:
            for cpf_c in clientes_afetados:
                restantes = conn.execute(
                    text("SELECT COUNT(*) FROM propostas WHERE cliente_cpf_cnpj = :cpf"),
                    {"cpf": cpf_c},
                ).scalar() or 0
                if int(restantes) == 0:
                    conn.execute(text("DELETE FROM propriedades WHERE cliente_cpf_cnpj = :cpf"), {"cpf": cpf_c})
                    conn.execute(text("DELETE FROM clientes WHERE cpf_cnpj = :cpf"), {"cpf": cpf_c})
                    qtd_clientes_apagados += 1

    # Se a proposta aberta em edição foi apagada, limpa o ID ativo da sessão
    pid_aberto = st.session_state.get("proposta_id_edicao")
    if pid_aberto and int(pid_aberto) in ids_limpos:
        st.session_state["proposta_id_edicao"] = None
        st.session_state["proposta_criado_por"] = ""
        st.session_state["proposta_atualizado_em"] = ""
        st.session_state["proposta_atualizado_por"] = ""
        st.session_state["_ultimo_hash_salvo"] = ""

    detalhes_log = (
        f"Excluídas {qtd_propostas_apagadas} proposta(s): "
        + "; ".join(resumo_auditoria[:15])
        + (" ..." if len(resumo_auditoria) > 15 else "")
    )
    if qtd_clientes_apagados:
        detalhes_log += f" | Clientes órfãos removidos: {qtd_clientes_apagados}"
    registrar_auditoria("EXCLUIR_HISTORICO", detalhes_log)
    return qtd_propostas_apagadas, qtd_clientes_apagados


def _testar_conexao_ativa():
    """Executa SELECT 1 rápido e, na primeira vez da sessão, roda as migrações idempotentes."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc_conn:
        return False, exc_conn

    if not st.session_state.get("_schema_verificado"):
        try:
            _executar_migracoes_schema(engine)
        except Exception:
            pass
        st.session_state["_schema_verificado"] = True
    return True, None


def verificar_login():
    """Autentica o usuário na tabela usuarios_sistema com diagnóstico prático de conexão."""
    if not st.session_state.get("usuario_logado"):
        st.markdown(f"## 🌱 {EMPRESA['nome_fantasia']}")

    if not st.session_state.get("_usuarios_sincronizados"):
        ok_db, exc_db = _testar_conexao_ativa()
        if not ok_db:
            st.caption("Sistema Web de Carta-Proposta, Análise Produtiva e Ordem de Serviço")
            _exibir_painel_erro_banco(exc_db, aviso_url=_aviso_url_banco)
            st.stop()
        sincronizar_usuarios_iniciais()
        st.session_state["_usuarios_sincronizados"] = True

    if st.session_state.get("usuario_logado"):
        try:
            u_live = carregar_usuario_db(st.session_state["usuario_logado"])
        except SQLAlchemyError as exc_live:
            _exibir_painel_erro_banco(exc_live, aviso_url=_aviso_url_banco)
            st.stop()
        if u_live:
            if not u_live["ativo"]:
                st.session_state.clear()
                st.error("⛔ Seu acesso foi desativado pelo Administrador.")
                st.stop()
            st.session_state["usuario_nome"] = u_live["nome"]
            st.session_state["usuario_perfil"] = u_live["perfil"]
            st.session_state["usuario_permissoes"] = u_live["permissoes"]
            st.session_state["usuario_sede"] = u_live["sede_unidade"]
        registrar_atividade_usuario(st.session_state["usuario_logado"], forcar=False)
        return st.session_state["usuario_logado"]

    st.caption("Sistema Web de Carta-Proposta, Análise Produtiva e Ordem de Serviço")

    col_e, col_m, col_d = st.columns([1, 1.5, 1])
    with col_m:
        with st.form("form_login"):
            st.subheader("Acesso Restrito à Equipe")
            email = st.text_input("E-mail de acesso").strip().lower()
            senha = st.text_input("Senha", type="password")
            entrar = st.form_submit_button("Entrar no Sistema", use_container_width=True)

            if entrar:
                try:
                    u_db = carregar_usuario_db(email)
                except SQLAlchemyError as exc_login:
                    st.session_state["_erro_login_db"] = exc_login
                    u_db = "ERRO_DB"

                if u_db == "ERRO_DB":
                    pass
                elif u_db is not None:
                    if not u_db["ativo"]:
                        st.error("⛔ Usuário desativado. Solicite a liberação ao Administrador.")
                    elif verificar_senha_hash(senha, u_db["senha_hash"]):
                        # Se o cofre ainda não tiver a senha atual legível (ex.: usuário antigo ou troca de chave),
                        # sincroniza automaticamente no login para o Admin Master nunca perder o acesso.
                        try:
                            tok_u_atual = u_db.get("senha_cofre") or ""
                            if (not tok_u_atual) or (descriptografar_senha_cofre(tok_u_atual) != senha) or (not _token_cofre_usa_chave_atual(tok_u_atual)):
                                with engine.begin() as conn_sc:
                                    novo_tok_sc = criptografar_senha_cofre(senha)
                                    conn_sc.execute(
                                        text("""
                                            UPDATE usuarios_sistema
                                            SET senha_cofre = :sc,
                                                senha_alterada_em = COALESCE(senha_alterada_em, NOW()),
                                                senha_alterada_por = CASE WHEN COALESCE(senha_alterada_por, '') = '' THEN :e ELSE senha_alterada_por END
                                            WHERE LOWER(email) = :e
                                        """),
                                        {"sc": novo_tok_sc, "e": u_db["email"].lower()},
                                    )
                                    if not tok_u_atual:
                                        conn_sc.execute(
                                            text("""
                                                INSERT INTO historico_senhas_cofre (
                                                    usuario_email, usuario_nome, senha_cofre, alterado_por, origem, alterado_em
                                                ) VALUES (:e, :n, :sc, :e, 'Sincronização automática no login', NOW())
                                            """),
                                            {"e": u_db["email"].lower(), "n": u_db["nome"], "sc": novo_tok_sc},
                                        )
                        except Exception:
                            pass
                        st.session_state["usuario_logado"] = u_db["email"]
                        st.session_state["usuario_nome"] = u_db["nome"]
                        st.session_state["usuario_perfil"] = u_db["perfil"]
                        st.session_state["usuario_permissoes"] = u_db["permissoes"]
                        st.session_state["usuario_sede"] = u_db["sede_unidade"]
                        registrar_atividade_usuario(u_db["email"], forcar=True)
                        st.rerun()
                    else:
                        st.error("E-mail ou senha incorretos. Verifique com a administração.")
                else:
                    usuarios_permitidos = dict(st.secrets.get("usuarios", {}))
                    mapa_lower = {k.strip().lower(): str(v) for k, v in usuarios_permitidos.items()}
                    if email in mapa_lower and senha == mapa_lower[email]:
                        perf = "ADMIN" if eh_admin_master(email) else "ATENDENTE"
                        st.session_state["usuario_logado"] = email
                        st.session_state["usuario_nome"] = email.split("@")[0].title()
                        st.session_state["usuario_perfil"] = perf
                        st.session_state["usuario_permissoes"] = dict(PERFIS_AUTORIZACAO[perf]["permissoes"])
                        st.session_state["usuario_sede"] = "MATRIZ — DIVINO (MG)"
                        st.rerun()
                    else:
                        st.error("E-mail ou senha incorretos. Verifique com a administração.")

        exc_pend_login = st.session_state.pop("_erro_login_db", None)
        if exc_pend_login is not None:
            _exibir_painel_erro_banco(exc_pend_login, aviso_url=_aviso_url_banco)
    st.stop()


usuario_atual = verificar_login()

# Carrega as configurações globais definidas pelo Admin Master (Empresa, Honorários, Parâmetros, Listas)
cfg_sys = carregar_configuracoes_sistema()
EMPRESA_ATUAL = cfg_sys["empresa"]
SISTEMA_ATUAL = cfg_sys["sistema"]
TAXA_CHEIA_ATUAL = cfg_sys["taxa_cheia"]
FAIXAS_HONORARIOS_ATUAL = cfg_sys["faixas_honorarios"]

# Se o Admin Master ativou o MODO MANUTENÇÃO, apenas o Admin Master consegue acessar o sistema
if SISTEMA_ATUAL.get("modo_manutencao") and not eh_admin_master(usuario_atual):
    st.markdown(f"## 🛠️ {EMPRESA_ATUAL['nome_fantasia']} — Sistema em Manutenção")
    st.warning(SISTEMA_ATUAL.get("mensagem_manutencao") or CONFIG_SISTEMA_PADRAO["mensagem_manutencao"])
    st.caption(f"Usuário logado: {usuario_atual}. Somente o Administrador Master possui acesso durante a manutenção.")
    if st.button("🚪 Sair do Sistema"):
        st.session_state.clear()
        st.rerun()
    st.stop()


# ============================================================================
# 4. FUNÇÕES AUXILIARES (CPF/CNPJ, CEP MULTI-PROVEDOR E CONVERSÃO LIMPA)
# ============================================================================
def apenas_digitos(valor):
    return re.sub(r"\D", "", str(valor or ""))


def fmt_dt_brasilia(valor, com_segundos=False):
    """Converte timestamp (UTC do PostgreSQL ou tz-aware) para Horário de Brasília (UTC-3)."""
    if valor is None or pd.isna(valor):
        return ""
    try:
        dt_v = pd.to_datetime(valor)
        if pd.isna(dt_v):
            return ""
        if dt_v.tzinfo is None:
            dt_v = dt_v.tz_localize("UTC")
        dt_br = dt_v.tz_convert(FUSO_BRASILIA)
        return dt_br.strftime("%d/%m/%Y %H:%M:%S" if com_segundos else "%d/%m/%Y %H:%M")
    except Exception:
        return str(valor)


def fmt_usuario_historico(email_val, nome_val=""):
    """Exibe 'Nome (email)' quando o nome estiver cadastrado, ou apenas o e-mail."""
    em = str(email_val or "").strip().lower()
    nm = str(nome_val or "").strip()
    if nm and em and nm.lower() != em:
        return f"{nm} ({em})"
    return nm or em


def cpf_digitos_reais(dig):
    """Confere se um CPF (11 dígitos) é matematicamente real (algoritmo oficial da Receita Federal)."""
    if len(dig) != 11 or not dig.isdigit() or len(set(dig)) == 1:
        return False
    nums = [int(c) for c in dig]
    soma1 = sum(nums[i] * (10 - i) for i in range(9))
    dv1 = (soma1 * 10) % 11
    if dv1 == 10:
        dv1 = 0
    if nums[9] != dv1:
        return False
    soma2 = sum(nums[i] * (11 - i) for i in range(10))
    dv2 = (soma2 * 10) % 11
    if dv2 == 10:
        dv2 = 0
    return nums[10] == dv2


def cnpj_digitos_reais(dig):
    """Confere se um CNPJ (14 dígitos) é matematicamente real (algoritmo oficial da Receita Federal)."""
    if len(dig) != 14 or not dig.isdigit() or len(set(dig)) == 1:
        return False
    nums = [int(c) for c in dig]
    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    r1 = sum(nums[i] * pesos1[i] for i in range(12)) % 11
    dv1 = 0 if r1 < 2 else (11 - r1)
    if nums[12] != dv1:
        return False
    pesos2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    r2 = sum(nums[i] * pesos2[i] for i in range(13)) % 11
    dv2 = 0 if r2 < 2 else (11 - r2)
    return nums[13] == dv2


def validar_cpf_cnpj(valor, permitir_vazio=False, somente_cpf=False, somente_cnpj=False):
    """
    Validação estrita + conferência matemática REAL (Receita Federal):
    - CPF: exatamente 11 números + dígitos verificadores válidos (rejeita 111.111.111-11, etc.)
    - CNPJ: exatamente 14 números + dígitos verificadores válidos
    """
    dig = apenas_digitos(valor)
    if not dig:
        if permitir_vazio:
            return True, "", ""
        if somente_cpf:
            return False, "Informe o CPF com exatamente 11 números.", ""
        if somente_cnpj:
            return False, "Informe o CNPJ com exatamente 14 números.", ""
        return False, "Informe o CPF (11 números) ou CNPJ (14 números).", ""

    if somente_cpf:
        if len(dig) != 11:
            return False, f"CPF inválido: deve conter exatamente 11 números (você digitou {len(dig)}).", dig
        if not cpf_digitos_reais(dig):
            return False, "CPF inexistente/inválido: os dígitos verificadores não conferem. Verifique a digitação.", dig
        return True, "", dig

    if somente_cnpj:
        if len(dig) != 14:
            return False, f"CNPJ inválido: deve conter exatamente 14 números (você digitou {len(dig)}).", dig
        if not cnpj_digitos_reais(dig):
            return False, "CNPJ inexistente/inválido: os dígitos verificadores não conferem. Verifique a digitação.", dig
        return True, "", dig

    if len(dig) == 11:
        if not cpf_digitos_reais(dig):
            return False, "CPF inexistente/inválido: os dígitos verificadores não conferem. Verifique a digitação.", dig
        return True, "", dig

    if len(dig) == 14:
        if not cnpj_digitos_reais(dig):
            return False, "CNPJ inexistente/inválido: os dígitos verificadores não conferem. Verifique a digitação.", dig
        return True, "", dig

    return (
        False,
        f"Quantidade inválida: CPF deve ter exatamente 11 números e CNPJ exatamente 14 números (você digitou {len(dig)}).",
        dig,
    )


def item_exige_gleba_kml(tipo_servico="", item_financiado="", cultura=""):
    """Retorna True se o serviço ou item financiado envolver plantio, reformas ou atividades com gleba."""
    texto = f"{tipo_servico or ''} {item_financiado or ''} {cultura or ''}"
    norm = "".join(
        ch for ch in unicodedata.normalize("NFKD", texto.upper())
        if not unicodedata.combining(ch)
    )
    return any(pal in norm for pal in PALAVRAS_CHAVE_GLEBA_KML)


def _haversine_metros(lat1, lon1, lat2, lon2):
    """Distância geodésica em metros entre duas coordenadas (WGS84)."""
    R = 6371008.8
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2.0) ** 2
    return 2.0 * R * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def calcular_metricas_gleba(coords_lat_lon, tipo="Polígono"):
    """
    Calcula área em hectares (ha), perímetro em metros e centroide (lat, lon)
    a partir de uma lista de pares [lat, lon].
    """
    pts = []
    for p in (coords_lat_lon or []):
        try:
            pts.append([round(float(p[0]), 7), round(float(p[1]), 7)])
        except (TypeError, ValueError, IndexError):
            continue
    if not pts:
        return 0.0, 0.0, None, None

    # Remove ponto de fechamento duplicado para contagem real de vértices
    if len(pts) > 2 and pts[0] == pts[-1]:
        pts_unicos = pts[:-1]
    else:
        pts_unicos = pts

    lat0 = sum(p[0] for p in pts_unicos) / len(pts_unicos)
    lon0 = sum(p[1] for p in pts_unicos) / len(pts_unicos)

    if len(pts_unicos) < 2:
        return 0.0, 0.0, round(lat0, 6), round(lon0, 6)

    # Perímetro / comprimento geodésico
    perim = 0.0
    for i in range(len(pts_unicos) - 1):
        perim += _haversine_metros(pts_unicos[i][0], pts_unicos[i][1], pts_unicos[i + 1][0], pts_unicos[i + 1][1])
    if tipo == "Polígono" and len(pts_unicos) >= 3:
        perim += _haversine_metros(pts_unicos[-1][0], pts_unicos[-1][1], pts_unicos[0][0], pts_unicos[0][1])

    # Área em m² -> hectares (projeção equiretangular local em torno do centroide — alta precisão para glebas rurais)
    area_ha = 0.0
    if tipo == "Polígono" and len(pts_unicos) >= 3:
        m_por_grau_lat = 111132.92 - 559.82 * math.cos(2 * math.radians(lat0)) + 1.175 * math.cos(4 * math.radians(lat0))
        m_por_grau_lon = 111412.84 * math.cos(math.radians(lat0)) - 93.5 * math.cos(3 * math.radians(lat0))
        xy = [((p[1] - lon0) * m_por_grau_lon, (p[0] - lat0) * m_por_grau_lat) for p in pts_unicos]
        soma = 0.0
        for i in range(len(xy)):
            x1, y1 = xy[i]
            x2, y2 = xy[(i + 1) % len(xy)]
            soma += (x1 * y2 - x2 * y1)
        area_m2 = abs(soma) / 2.0
        area_ha = area_m2 / 10000.0

    return round(area_ha, 4), round(perim, 2), round(lat0, 6), round(lon0, 6)


def _parse_kml_coordinates_text(texto_coords):
    """Converte string KML 'lon,lat,alt lon,lat,alt ...' em lista [[lat, lon], ...]."""
    pts = []
    for token in re.split(r"\s+", str(texto_coords or "").strip()):
        if not token:
            continue
        partes = token.split(",")
        if len(partes) >= 2:
            try:
                lon = float(partes[0])
                lat = float(partes[1])
                if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                    pts.append([round(lat, 7), round(lon, 7)])
            except ValueError:
                continue
    return pts



def normalizar_numero_car(valor):
    """
    Normaliza e valida o número de registro/recibo do CAR (SICAR):
    Formato padrão: UF-CODIGO_IBGE_7_DIGITOS-HASH_32_HEX
    Ex.: MG-3122306-4D7E91B8A2C34E5F9A1B2C3D4E5F6789
    Retorna (eh_valido, codigo_formatado, uf, mensagem_erro).
    """
    bruto = re.sub(r"[^A-Za-z0-9]", "", str(valor or "")).upper()
    if not bruto:
        return False, "", "", "Informe o número do recibo/registro do CAR (ex.: MG-3122306-4D7E...)."
    m = re.match(r"^([A-Z]{2})(\d{7})([0-9A-F]{32})$", bruto)
    if not m:
        return (
            False,
            str(valor or "").strip().upper(),
            "",
            "Formato de CAR inválido. O número oficial possui UF + 7 dígitos do município + 32 caracteres (ex.: MG-3122306-4D7E91B8A2C34E5F9A1B2C3D4E5F6789).",
        )
    uf, ibge7, hash32 = m.group(1), m.group(2), m.group(3)
    ufs_validas = {
        "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
        "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
        "SP", "SE", "TO",
    }
    if uf not in ufs_validas:
        return False, f"{uf}-{ibge7}-{hash32}", uf, f"UF '{uf}' inválida no número do CAR."
    return True, f"{uf}-{ibge7}-{hash32}", uf, ""


def extrair_numero_car_de_texto_ou_pdf(texto_ou_bytes, nome_arquivo=""):
    """Localiza o número oficial do CAR (com ou sem pontos, ex.: UF-IBGE7-XXXX.XXXX...) no nome, texto ou PDF."""
    fontes = []
    if nome_arquivo:
        fontes.append(str(nome_arquivo))
    if isinstance(texto_ou_bytes, (bytes, bytearray)):
        fontes.append(_extrair_texto_rapido_pdf(bytes(texto_ou_bytes), max_chars=25000))
    else:
        fontes.append(str(texto_ou_bytes or ""))

    for txt in fontes:
        if not txt:
            continue
        # Formato oficial com pontos (ex.: MG-3102605-6702.88C7.6F99.4103.8103.7360.DBA8.99D5) ou sem pontos
        m_dot = re.search(r"([A-Za-z]{2})\s*-\s*(\d{7})\s*-\s*((?:[0-9A-Fa-f]{4}[.\s-]?){7}[0-9A-Fa-f]{4})", txt)
        if m_dot:
            ok_c, cod_c, _, _ = normalizar_numero_car(f"{m_dot.group(1)}{m_dot.group(2)}{m_dot.group(3)}")
            if ok_c:
                return cod_c
        m = re.search(r"([A-Za-z]{2})\s*-\s*(\d{7})\s*-\s*([0-9A-Fa-f]{32})", txt)
        if m:
            ok_c, cod_c, _, _ = normalizar_numero_car(f"{m.group(1)}{m.group(2)}{m.group(3)}")
            if ok_c:
                return cod_c
        m2 = re.search(r"([A-Za-z]{2})(\d{7})([0-9A-Fa-f]{32})", txt)
        if m2:
            ok_c, cod_c, _, _ = normalizar_numero_car(f"{m2.group(1)}{m2.group(2)}{m2.group(3)}")
            if ok_c:
                return cod_c
    return ""


def _utm_sirgas2000_para_latlon(easting, northing, zona=23, hemisferio_sul=True):
    """Converte coordenadas UTM (SIRGAS 2000 / WGS84) para (lat, lon) em graus decimais."""
    a = 6378137.0
    f = 1.0 / 298.257222101
    e2 = 2 * f - f * f
    e_prime2 = e2 / (1.0 - e2)
    k0 = 0.9996

    x = float(easting) - 500000.0
    y = float(northing) - (10000000.0 if hemisferio_sul else 0.0)

    lon0 = math.radians((int(zona) - 1) * 6 - 180 + 3)
    m = y / k0
    mu = m / (a * (1.0 - e2 / 4.0 - 3.0 * (e2 ** 2) / 64.0 - 5.0 * (e2 ** 3) / 256.0))

    e1 = (1.0 - math.sqrt(1.0 - e2)) / (1.0 + math.sqrt(1.0 - e2))
    phi1 = (
        mu
        + (3.0 * e1 / 2.0 - 27.0 * (e1 ** 3) / 32.0) * math.sin(2.0 * mu)
        + (21.0 * (e1 ** 2) / 16.0 - 55.0 * (e1 ** 4) / 32.0) * math.sin(4.0 * mu)
        + (151.0 * (e1 ** 3) / 96.0) * math.sin(6.0 * mu)
        + (1097.0 * (e1 ** 4) / 512.0) * math.sin(8.0 * mu)
    )

    sin_p = math.sin(phi1)
    cos_p = math.cos(phi1)
    tan_p = math.tan(phi1)
    n1 = a / math.sqrt(1.0 - e2 * (sin_p ** 2))
    t1 = tan_p ** 2
    c1 = e_prime2 * (cos_p ** 2)
    r1 = a * (1.0 - e2) / ((1.0 - e2 * (sin_p ** 2)) ** 1.5)
    d = x / (n1 * k0)

    lat = phi1 - (n1 * tan_p / r1) * (
        (d ** 2) / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * (c1 ** 2) - 9.0 * e_prime2) * (d ** 4) / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * (t1 ** 2) - 252.0 * e_prime2 - 3.0 * (c1 ** 2)) * (d ** 6) / 720.0
    )
    lon = lon0 + (
        d
        - (1.0 + 2.0 * t1 + c1) * (d ** 3) / 6.0
        + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * (c1 ** 2) + 8.0 * e_prime2 + 24.0 * (t1 ** 2)) * (d ** 5) / 120.0
    ) / cos_p

    return round(math.degrees(lat), 7), round(math.degrees(lon), 7)


def importar_shapefile_zip_car(nome_arquivo, conteudo_bytes, zona_utm_padrao=23):
    """
    Lê arquivos .ZIP contendo Shapefile (.shp) baixados do portal público do CAR (SICAR)
    usando apenas struct da biblioteca padrão Python — zero dependências externas.
    """
    with zipfile.ZipFile(io.BytesIO(conteudo_bytes), "r") as zf:
        shp_names = [n for n in zf.namelist() if n.lower().endswith(".shp")]
        if not shp_names:
            raise ValueError("O arquivo .ZIP não contém nenhum arquivo Shapefile (.shp) nem .kml.")
        # Prioriza o shapefile de perímetro do imóvel se houver vários no ZIP do CAR
        shp_escolhido = shp_names[0]
        for nm in shp_names:
            nl = nm.lower()
            if "imovel" in nl or "area_imovel" in nl or "perimetro" in nl:
                shp_escolhido = nm
                break
        shp_bytes = zf.read(shp_escolhido)

        # Tenta detectar fuso UTM pelo arquivo .prj se existir
        zona_utm = int(zona_utm_padrao)
        prj_names = [n for n in zf.namelist() if n.lower().endswith(".prj")]
        if prj_names:
            prj_txt = zf.read(prj_names[0]).decode("latin-1", errors="ignore").upper()
            mz = re.search(r"ZONE[_\s]*(\d{2})S", prj_txt)
            if mz:
                zona_utm = int(mz.group(1))

    if len(shp_bytes) < 100:
        raise ValueError("Arquivo .shp inválido ou corrompido.")

    pos = 100
    glebas = []
    idx_rec = 1
    while pos + 8 <= len(shp_bytes):
        rec_num, content_len_words = struct.unpack(">ii", shp_bytes[pos:pos + 8])
        pos += 8
        content_bytes = content_len_words * 2
        if content_bytes <= 0 or pos + content_bytes > len(shp_bytes):
            break
        rec_data = shp_bytes[pos:pos + content_bytes]
        pos += content_bytes

        shape_type = struct.unpack("<i", rec_data[:4])[0]
        if shape_type in (5, 15, 25):  # Polygon, PolygonZ, PolygonM
            num_parts, num_points = struct.unpack("<ii", rec_data[36:44])
            parts = list(struct.unpack(f"<{num_parts}i", rec_data[44:44 + 4 * num_parts]))
            pts_offset = 44 + 4 * num_parts
            raw_pts = []
            for i_pt in range(num_points):
                off = pts_offset + i_pt * 16
                if off + 16 > len(rec_data):
                    break
                x_v, y_v = struct.unpack("<dd", rec_data[off:off + 16])
                if abs(x_v) > 180.0 or abs(y_v) > 90.0:
                    lat_v, lon_v = _utm_sirgas2000_para_latlon(x_v, y_v, zona=zona_utm, hemisferio_sul=True)
                else:
                    lat_v, lon_v = round(y_v, 7), round(x_v, 7)
                raw_pts.append([lat_v, lon_v])

            # Extrai o anel externo principal de cada parte do polígono
            for p_i in range(num_parts):
                ini = parts[p_i]
                fim = parts[p_i + 1] if (p_i + 1 < num_parts) else len(raw_pts)
                anel = raw_pts[ini:fim]
                if len(anel) >= 3:
                    a_ha, p_m, clat, clon = calcular_metricas_gleba(anel, "Polígono")
                    anel_clean = anel[:-1] if (len(anel) > 2 and anel[0] == anel[-1]) else anel
                    rot_parte = f"Perímetro CAR ({os.path.basename(shp_escolhido)})" if (idx_rec == 1 and num_parts == 1) else f"Perímetro CAR — Parte {idx_rec}.{p_i + 1}"
                    glebas.append({
                        "nome": rot_parte,
                        "tipo": "Polígono",
                        "area_ha": a_ha,
                        "perimetro_m": p_m,
                        "centro_lat": clat,
                        "centro_lon": clon,
                        "vertices": len(anel_clean),
                        "coordenadas": anel_clean,
                        "observacao": f"Importado de Shapefile CAR ({os.path.basename(shp_escolhido)})",
                        "arquivo_origem": str(nome_arquivo or ""),
                    })
            idx_rec += 1

    return glebas


def _traduzir_status_car_sicar(ind_status, des_condic=""):
    st = str(ind_status or "").strip().upper()
    mapa = {
        "AT": "ATIVO",
        "PE": "PENDENTE",
        "SU": "SUSPENSO",
        "CA": "CANCELADO",
    }
    rot = mapa.get(st, st or "CONSULTADO")
    cond = str(des_condic or "").strip()
    return f"{rot} — {cond}" if cond else rot


def extrair_glebas_de_geojson_sicar(geojson_dict, cod_car_padrao=""):
    """
    Converte a resposta GeoJSON retornada pelo GeoServer WFS do SICAR em lista de glebas
    padronizadas + metadados oficiais do imóvel no CAR.
    """
    if not isinstance(geojson_dict, dict):
        return [], {}
    features = geojson_dict.get("features") or []
    if not features:
        return [], {}

    glebas = []
    meta_principal = {}

    for idx_f, feat in enumerate(features, start=1):
        if not isinstance(feat, dict):
            continue
        props = feat.get("properties") or {}
        geom = feat.get("geometry") or {}
        gtype = str(geom.get("type") or "")
        coords_raw = geom.get("coordinates") or []

        cod_imovel = str(props.get("cod_imovel") or cod_car_padrao or "").strip()
        municipio = str(props.get("municipio") or props.get("nom_munici") or "").strip()
        uf = str(props.get("cod_estado") or cod_imovel[:2] or "").strip().upper()
        area_car_ha = round(float(props.get("num_area") or 0.0), 4)
        status_car = _traduzir_status_car_sicar(props.get("ind_status"), props.get("des_condic"))
        tema_car = str(props.get("nom_tema") or "Área do Imóvel").strip()

        if idx_f == 1:
            meta_principal = {
                "numero_car": cod_imovel,
                "municipio": municipio,
                "uf": uf,
                "municipio_uf": f"{municipio} - {uf}".strip(" -") if municipio else "",
                "area_car_ha": area_car_ha,
                "status_car": status_car,
                "ind_status_raw": str(props.get("ind_status") or "").strip().upper(),
                "condicao_car": str(props.get("des_condic") or "").strip(),
                "tema": tema_car,
            }

        aneis_externos = []
        if gtype == "Polygon" and coords_raw:
            aneis_externos.append(coords_raw[0])
        elif gtype == "MultiPolygon" and coords_raw:
            for poly in coords_raw:
                if poly and poly[0]:
                    aneis_externos.append(poly[0])

        for idx_a, anel_lonlat in enumerate(aneis_externos, start=1):
            pts_latlon = []
            for c_pair in anel_lonlat:
                try:
                    lon_v = float(c_pair[0])
                    lat_v = float(c_pair[1])
                    if -90.0 <= lat_v <= 90.0 and -180.0 <= lon_v <= 180.0:
                        pts_latlon.append([round(lat_v, 7), round(lon_v, 7)])
                except (TypeError, ValueError, IndexError):
                    continue
            if len(pts_latlon) >= 3:
                a_ha, p_m, clat, clon = calcular_metricas_gleba(pts_latlon, "Polígono")
                pts_clean = pts_latlon[:-1] if (len(pts_latlon) > 2 and pts_latlon[0] == pts_latlon[-1]) else pts_latlon
                nome_gl = f"CAR {cod_imovel}" if len(aneis_externos) == 1 else f"CAR {cod_imovel} — Gleba {idx_a}"
                glebas.append({
                    "nome": nome_gl,
                    "tipo": "Polígono",
                    "area_ha": a_ha if a_ha > 0 else area_car_ha,
                    "perimetro_m": p_m,
                    "centro_lat": clat,
                    "centro_lon": clon,
                    "vertices": len(pts_clean),
                    "coordenadas": pts_clean,
                    "observacao": f"Consulta SICAR ({status_car}) | Área oficial CAR: {area_car_ha:.4f} ha",
                    "arquivo_origem": f"SICAR Online ({cod_imovel})",
                })

    return glebas, meta_principal


def _criar_contextos_ssl_sicar():
    """
    Constrói perfis SSLContext compatíveis com o servidor geoserver.car.gov.br.
    Em OpenSSL 3.0 (Python 3.12+ / Streamlit Cloud), o padrão DEFAULT@SECLEVEL=2 e TLS 1.3
    causa `[SSL: SSLV3_ALERT_HANDSHAKE_FAILURE]` porque o servidor do SICAR usa cifras RSA legadas.
    """
    perfis = [
        ("TLS1.2 + ALL@SECLEVEL=0", True, "ALL:@SECLEVEL=0"),
        ("TLS1.2 + DEFAULT@SECLEVEL=0", True, "DEFAULT@SECLEVEL=0"),
        ("AutoTLS + ALL@SECLEVEL=0", False, "ALL:@SECLEVEL=0"),
        ("AutoTLS + DEFAULT@SECLEVEL=1", False, "DEFAULT@SECLEVEL=1"),
    ]
    contextos = []
    for nome_p, forcar_tls12, ciphers_str in perfis:
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            ctx.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
            if forcar_tls12 and hasattr(ssl, "TLSVersion"):
                ctx.maximum_version = ssl.TLSVersion.TLSv1_2
            ctx.set_ciphers(ciphers_str)
            contextos.append((nome_p, ctx))
        except Exception:
            continue
    if not contextos:
        contextos.append(("Fallback Unverified", ssl._create_unverified_context()))
    return contextos


def _baixar_url_sicar_tolerante(url, timeout_seg=25):
    """
    Efetua requisição GET ao GeoServer do SICAR testando perfis SSL compatíveis com cifras
    legadas (corrigindo SSLV3_ALERT_HANDSHAKE_FAILURE) e, se necessário, fallback via curl.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
    }
    erros = []
    for nome_ctx, ctx_ssl in _criar_contextos_ssl_sicar():
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout_seg, context=ctx_ssl) as resp:
                return True, resp.read().decode("utf-8", errors="replace"), ""
        except Exception as exc:
            msg_e = str(exc)
            erros.append(f"{nome_ctx}: {msg_e}")
            # Se não foi erro de SSL/handshake (ex.: timeout ou HTTP 5xx), não precisa testar outros perfis SSL na mesma URL
            if "SSL" not in msg_e.upper() and "HANDSHAKE" not in msg_e.upper():
                break

    # Fallback seguro via curl (sem shell) — útil em servidores Linux com OpenSSL restritivo
    try:
        proc = subprocess.run(
            [
                "curl",
                "-sSkL",
                "--tls-max", "1.2",
                "--ciphers", "DEFAULT@SECLEVEL=0",
                "--max-time", str(int(timeout_seg)),
                "-H", "Accept: application/json",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=int(timeout_seg) + 5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return True, proc.stdout, ""
        if proc.stderr.strip():
            erros.append(f"curl: {proc.stderr.strip()[:160]}")
    except Exception:
        pass

    return False, "", "; ".join(erros[:2])


def consultar_poligono_car_online(numero_car_raw, timeout_seg=25):
    """
    Consulta o perímetro georreferenciado e os dados cadastrais do imóvel diretamente
    no GeoServer WFS público do SICAR (geoserver.car.gov.br) pelo número do recibo CAR.
    Compatível com cifras SSL legadas do servidor federal (evita SSLV3_ALERT_HANDSHAKE_FAILURE).
    Retorna (sucesso, glebas_lista, meta_car, mensagem).
    """
    ok_fmt, cod_car, uf, msg_err = normalizar_numero_car(numero_car_raw)
    if not ok_fmt:
        return False, [], {}, msg_err

    uf_layer = "DF" if uf == "DF" else uf.lower()
    type_name = f"sicar:sicar_imoveis_{uf_layer}"

    # Prepara também formato com pontos caso algum estado/camada armazene pontuado
    partes_c = cod_car.split("-")
    cod_car_pontos = (
        f"{partes_c[0]}-{partes_c[1]}-" + ".".join(partes_c[2][i:i + 4] for i in range(0, 32, 4))
        if len(partes_c) == 3 and len(partes_c[2]) == 32
        else cod_car
    )

    consultas = [
        ("https://geoserver.car.gov.br/geoserver/sicar/wfs", {
            "service": "WFS",
            "version": "2.0.0",
            "request": "GetFeature",
            "typeNames": type_name,
            "outputFormat": "application/json",
            "srsName": "EPSG:4326",
            "CQL_FILTER": f"cod_imovel='{cod_car}'",
        }),
        ("https://geoserver.car.gov.br/geoserver/sicar/ows", {
            "service": "WFS",
            "version": "1.0.0",
            "request": "GetFeature",
            "typeName": type_name,
            "outputFormat": "application/json",
            "srsName": "EPSG:4326",
            "CQL_FILTER": f"cod_imovel='{cod_car}'",
        }),
    ]

    erros_net = []
    respondeu_vazio = False
    for base_url, params in consultas:
        url = f"{base_url}?{urllib.parse.urlencode(params)}"
        ok_req, raw_txt, err_req = _baixar_url_sicar_tolerante(url, timeout_seg=timeout_seg)
        if not ok_req:
            erros_net.append(err_req)
            continue

        txt_s = raw_txt.strip()
        if not txt_s.startswith("{"):
            erros_net.append("Servidor SICAR retornou resposta XML/HTML (possível instabilidade temporária).")
            continue
        try:
            data_json = json.loads(txt_s)
        except Exception as exc_j:
            erros_net.append(f"JSON inválido do SICAR: {exc_j}")
            continue

        glebas, meta = extrair_glebas_de_geojson_sicar(data_json, cod_car_padrao=cod_car)
        if glebas:
            return (
                True,
                glebas,
                meta,
                f"Imóvel localizado no SICAR ({cod_car}) — Status: {meta.get('status_car', 'ATIVO')} | Área CAR: {meta.get('area_car_ha', 0.0):.4f} ha.",
            )

        # Se retornou JSON válido mas 0 feições, tenta 1 vez com o código pontuado
        if cod_car_pontos != cod_car:
            p_dot = dict(params)
            p_dot["CQL_FILTER"] = f"cod_imovel='{cod_car_pontos}'"
            ok_dot, raw_dot, _ = _baixar_url_sicar_tolerante(f"{base_url}?{urllib.parse.urlencode(p_dot)}", timeout_seg=timeout_seg)
            if ok_dot and raw_dot.strip().startswith("{"):
                try:
                    gl_d, mt_d = extrair_glebas_de_geojson_sicar(json.loads(raw_dot), cod_car_padrao=cod_car)
                    if gl_d:
                        return (
                            True,
                            gl_d,
                            mt_d,
                            f"Imóvel localizado no SICAR ({cod_car}) — Status: {mt_d.get('status_car', 'ATIVO')} | Área CAR: {mt_d.get('area_car_ha', 0.0):.4f} ha.",
                        )
                except Exception:
                    pass
        respondeu_vazio = True
        break

    if respondeu_vazio:
        return (
            False,
            [],
            {},
            f"Nenhum polígono encontrado na base pública do SICAR para o código '{cod_car}'. Confira se o número do recibo está correto ou importe o Shapefile (.zip) / KML.",
        )

    return (
        False,
        [],
        {},
        "O servidor público do SICAR (geoserver.car.gov.br) está instável ou bloqueou a consulta automática no momento ("
        + (erros_net[0] if erros_net else "sem resposta")
        + "). Você pode baixar o Shapefile (.zip) no portal consulta.car.gov.br e importar logo ao lado!",
    )

def importar_arquivo_kml_kmz(nome_arquivo, conteudo_bytes):
    """
    Lê arquivos .KML ou .KMZ (Google Earth) usando apenas biblioteca padrão Python,
    extraindo todas as glebas (Polígonos, Linhas e Pontos) com área (ha) e perímetro (m).
    """
    kml_bytes = conteudo_bytes
    nome_low = str(nome_arquivo or "").lower()
    if nome_low.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(conteudo_bytes), "r") as zf:
            nomes_zip = zf.namelist()
            if any(n.lower().endswith(".shp") for n in nomes_zip):
                return importar_shapefile_zip_car(nome_arquivo, conteudo_bytes)
            kml_names = [n for n in nomes_zip if n.lower().endswith(".kml")]
            if kml_names:
                kml_bytes = zf.read(kml_names[0])
            else:
                raise ValueError("O arquivo .ZIP não contém nenhum arquivo Shapefile (.shp) nem .kml.")
    elif nome_low.endswith(".kmz"):
        with zipfile.ZipFile(io.BytesIO(conteudo_bytes), "r") as zf:
            kml_names = [n for n in zf.namelist() if n.lower().endswith(".kml")]
            if not kml_names:
                raise ValueError("O arquivo KMZ não contém nenhum arquivo .kml interno.")
            kml_bytes = zf.read(kml_names[0])

    # Decodifica tolerando BOM UTF-8 ou Latin-1
    try:
        kml_txt = kml_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        kml_txt = kml_bytes.decode("latin-1", errors="ignore")

    root = ET.fromstring(kml_txt)

    def _tag_local(el):
        return el.tag.split("}", 1)[-1] if "}" in el.tag else el.tag

    glebas = []
    idx_auto = 1
    for elem in root.iter():
        if _tag_local(elem) != "Placemark":
            continue

        nome_g = ""
        desc_g = ""
        for ch in elem:
            tl = _tag_local(ch)
            if tl == "name" and ch.text:
                nome_g = ch.text.strip()
            elif tl == "description" and ch.text:
                desc_g = re.sub(r"<[^>]+>", " ", ch.text).strip()

        encontrou_geom = False
        # Polígonos
        for sub in elem.iter():
            tl_sub = _tag_local(sub)
            if tl_sub == "Polygon":
                coord_el = None
                for c_sub in sub.iter():
                    if _tag_local(c_sub) == "outerBoundaryIs":
                        for c2 in c_sub.iter():
                            if _tag_local(c2) == "coordinates" and c2.text:
                                coord_el = c2
                                break
                        if coord_el is not None:
                            break
                if coord_el is None:
                    for c_sub in sub.iter():
                        if _tag_local(c_sub) == "coordinates" and c_sub.text:
                            coord_el = c_sub
                            break
                if coord_el is not None:
                    pts = _parse_kml_coordinates_text(coord_el.text)
                    if len(pts) >= 3:
                        area_ha, perim_m, clat, clon = calcular_metricas_gleba(pts, "Polígono")
                        pts_clean = pts[:-1] if (len(pts) > 2 and pts[0] == pts[-1]) else pts
                        glebas.append({
                            "nome": nome_g or f"Gleba {idx_auto}",
                            "tipo": "Polígono",
                            "area_ha": area_ha,
                            "perimetro_m": perim_m,
                            "centro_lat": clat,
                            "centro_lon": clon,
                            "vertices": len(pts_clean),
                            "coordenadas": pts_clean,
                            "observacao": desc_g[:200],
                            "arquivo_origem": str(nome_arquivo or ""),
                        })
                        idx_auto += 1
                        encontrou_geom = True
            elif tl_sub == "LineString":
                for c_sub in sub.iter():
                    if _tag_local(c_sub) == "coordinates" and c_sub.text:
                        pts = _parse_kml_coordinates_text(c_sub.text)
                        if len(pts) >= 2:
                            area_ha, perim_m, clat, clon = calcular_metricas_gleba(pts, "Linha")
                            glebas.append({
                                "nome": nome_g or f"Traçado {idx_auto}",
                                "tipo": "Linha",
                                "area_ha": 0.0,
                                "perimetro_m": perim_m,
                                "centro_lat": clat,
                                "centro_lon": clon,
                                "vertices": len(pts),
                                "coordenadas": pts,
                                "observacao": desc_g[:200],
                                "arquivo_origem": str(nome_arquivo or ""),
                            })
                            idx_auto += 1
                            encontrou_geom = True
                        break
            elif tl_sub == "Point":
                for c_sub in sub.iter():
                    if _tag_local(c_sub) == "coordinates" and c_sub.text:
                        pts = _parse_kml_coordinates_text(c_sub.text)
                        if pts:
                            _, _, clat, clon = calcular_metricas_gleba(pts, "Ponto")
                            glebas.append({
                                "nome": nome_g or f"Ponto {idx_auto}",
                                "tipo": "Ponto",
                                "area_ha": 0.0,
                                "perimetro_m": 0.0,
                                "centro_lat": clat,
                                "centro_lon": clon,
                                "vertices": 1,
                                "coordenadas": pts[:1],
                                "observacao": desc_g[:200],
                                "arquivo_origem": str(nome_arquivo or ""),
                            })
                            idx_auto += 1
                            encontrou_geom = True
                        break
        if not encontrou_geom:
            # Fallback para coordenadas soltas no Placemark
            for c_sub in elem.iter():
                if _tag_local(c_sub) == "coordinates" and c_sub.text:
                    pts = _parse_kml_coordinates_text(c_sub.text)
                    if pts:
                        tipo_fb = "Polígono" if len(pts) >= 3 else ("Linha" if len(pts) == 2 else "Ponto")
                        area_ha, perim_m, clat, clon = calcular_metricas_gleba(pts, tipo_fb)
                        pts_clean = pts[:-1] if (tipo_fb == "Polígono" and len(pts) > 2 and pts[0] == pts[-1]) else pts
                        glebas.append({
                            "nome": nome_g or f"Gleba {idx_auto}",
                            "tipo": tipo_fb,
                            "area_ha": area_ha,
                            "perimetro_m": perim_m,
                            "centro_lat": clat,
                            "centro_lon": clon,
                            "vertices": len(pts_clean),
                            "coordenadas": pts_clean,
                            "observacao": desc_g[:200],
                            "arquivo_origem": str(nome_arquivo or ""),
                        })
                        idx_auto += 1
                    break

    return glebas


def gerar_kml_google_earth(glebas, titulo_doc="Glebas Demarcadas — Regularize Assessoria Rural"):
    """Exporta a lista de glebas para um arquivo .KML padrão pronto para abrir no Google Earth."""
    def _esc_xml(txt):
        return (
            str(txt or "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    placemarks = []
    for g in (glebas or []):
        coords = g.get("coordenadas") or []
        if not coords:
            continue
        tipo = g.get("tipo", "Polígono")
        nome = _esc_xml(g.get("nome") or "Gleba")
        desc = _esc_xml(
            f"Área: {float(g.get('area_ha') or 0.0):.4f} ha | "
            f"Perímetro: {float(g.get('perimetro_m') or 0.0):.2f} m"
            + (f" | Obs: {g.get('observacao')}" if g.get("observacao") else "")
        )
        if tipo == "Polígono" and len(coords) >= 3:
            ring = list(coords)
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            coords_str = " ".join(f"{p[1]},{p[0]},0" for p in ring)
            geom_xml = f"""
      <Polygon>
        <tessellate>1</tessellate>
        <outerBoundaryIs>
          <LinearRing>
            <coordinates>{coords_str}</coordinates>
          </LinearRing>
        </outerBoundaryIs>
      </Polygon>"""
        elif tipo == "Linha" and len(coords) >= 2:
            coords_str = " ".join(f"{p[1]},{p[0]},0" for p in coords)
            geom_xml = f"""
      <LineString>
        <tessellate>1</tessellate>
        <coordinates>{coords_str}</coordinates>
      </LineString>"""
        else:
            p0 = coords[0]
            geom_xml = f"""
      <Point>
        <coordinates>{p0[1]},{p0[0]},0</coordinates>
      </Point>"""

        placemarks.append(f"""    <Placemark>
      <name>{nome}</name>
      <description>{desc}</description>
      <styleUrl>#glebaRegularize</styleUrl>{geom_xml}
    </Placemark>""")

    kml_out = f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>{_esc_xml(titulo_doc)}</name>
    <Style id="glebaRegularize">
      <LineStyle>
        <color>ff00ff00</color>
        <width>3</width>
      </LineStyle>
      <PolyStyle>
        <color>66166534</color>
      </PolyStyle>
    </Style>
{chr(10).join(placemarks)}
  </Document>
</kml>
"""
    return kml_out.encode("utf-8")


def montar_html_mapa_satelite_glebas(glebas):
    """
    Gera um mapa de satélite interativo (Leaflet + Esri World Imagery / Google Earth style)
    mostrando todas as glebas demarcadas e permitindo clicar no mapa para capturar coordenadas
    de novos vértices e copiar direto para o formulário de demarcação.
    """
    dados_js = json.dumps(glebas or [], ensure_ascii=False)
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8" />
      <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
      <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
      <style>
        html, body {{ margin: 0; padding: 0; font-family: Arial, sans-serif; }}
        #map {{ width: 100%; height: 390px; border-radius: 10px; border: 1px solid #CBD5E1; }}
        #painel-coords {{
          margin-top: 6px; padding: 8px 10px; background: #F8FAFC; border: 1px solid #CBD5E1;
          border-radius: 8px; font-size: 12px; color: #1E293B; display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
        }}
        #txt-pontos {{
          flex: 1; min-width: 240px; font-family: monospace; font-size: 11px; padding: 4px 6px;
          border: 1px solid #94A3B8; border-radius: 6px; background: #FFFFFF;
        }}
        @media (max-width: 640px) {{
          #map {{ height: 280px; }}
          #txt-pontos {{ min-width: 140px; width: 100%; }}
        }}
        .btn-m {{
          background: #166534; color: #FFFFFF; border: none; border-radius: 6px;
          padding: 5px 10px; font-size: 12px; cursor: pointer; font-weight: 600;
        }}
        .btn-m-sec {{
          background: #E2E8F0; color: #1E293B; border: none; border-radius: 6px;
          padding: 5px 10px; font-size: 12px; cursor: pointer; font-weight: 600;
        }}
      </style>
    </head>
    <body>
      <div id="map"></div>
      <div id="painel-coords">
        <span><b>📍 Demarcar no mapa:</b> clique nos cantos da gleba e clique em <b>Copiar Coordenadas</b> para colar abaixo:</span>
        <input id="txt-pontos" type="text" readonly placeholder="Clique no mapa de satélite para capturar pontos (lat, lon)..." />
        <button class="btn-m" onclick="copiarPontos()">📋 Copiar Coordenadas</button>
        <button class="btn-m-sec" onclick="limparRascunho()">🧹 Limpar Pontos</button>
      </div>
      <script>
        const glebas = {dados_js};
        const satelite = L.tileLayer(
          'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}',
          {{ maxZoom: 19, attribution: 'Satélite © Esri' }}
        );
        const ruas = L.tileLayer(
          'https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',
          {{ maxZoom: 19, attribution: '© OpenStreetMap' }}
        );
        const map = L.map('map', {{ center: [-20.612, -42.152], zoom: 12, layers: [satelite] }});
        L.control.layers({{ '🛰️ Satélite': satelite, '🗺️ Mapa': ruas }}).addTo(map);

        const grupo = L.featureGroup().addTo(map);
        glebas.forEach(function(g, idx) {{
          const pts = g.coordenadas || [];
          if (!pts.length) return;
          const popup = '<b>' + (g.nome || ('Gleba ' + (idx + 1))) + '</b><br/>'
            + 'Tipo: ' + (g.tipo || 'Polígono') + '<br/>'
            + 'Área: <b>' + Number(g.area_ha || 0).toFixed(4) + ' ha</b><br/>'
            + 'Perímetro: ' + Number(g.perimetro_m || 0).toFixed(1) + ' m';
          if (g.tipo === 'Polígono' && pts.length >= 3) {{
            L.polygon(pts, {{ color: '#22C55E', weight: 3, fillColor: '#166534', fillOpacity: 0.35 }}).bindPopup(popup).addTo(grupo);
          }} else if (g.tipo === 'Linha' && pts.length >= 2) {{
            L.polyline(pts, {{ color: '#FACC15', weight: 4 }}).bindPopup(popup).addTo(grupo);
          }} else {{
            L.marker(pts[0]).bindPopup(popup).addTo(grupo);
          }}
        }});

        if (grupo.getLayers().length > 0) {{
          map.fitBounds(grupo.getBounds(), {{ padding: [25, 25], maxZoom: 17 }});
        }}

        let rascunhoPts = [];
        const rascunhoGrupo = L.featureGroup().addTo(map);
        let rascunhoPoly = null;

        function atualizarRascunho() {{
          rascunhoGrupo.clearLayers();
          rascunhoPts.forEach(function(pt, i) {{
            L.circleMarker(pt, {{ radius: 5, color: '#EF4444', fillColor: '#FFFFFF', fillOpacity: 1, weight: 2 }})
              .bindTooltip('V' + (i + 1))
              .addTo(rascunhoGrupo);
          }});
          if (rascunhoPts.length >= 3) {{
            rascunhoPoly = L.polygon(rascunhoPts, {{ color: '#EF4444', weight: 2, dashArray: '5,5', fillColor: '#EF4444', fillOpacity: 0.2 }}).addTo(rascunhoGrupo);
          }} else if (rascunhoPts.length === 2) {{
            rascunhoPoly = L.polyline(rascunhoPts, {{ color: '#EF4444', weight: 2, dashArray: '5,5' }}).addTo(rascunhoGrupo);
          }}
          const txt = rascunhoPts.map(p => p[0].toFixed(6) + ', ' + p[1].toFixed(6)).join(' ; ');
          document.getElementById('txt-pontos').value = txt;
        }}

        map.on('click', function(e) {{
          rascunhoPts.push([e.latlng.lat, e.latlng.lng]);
          atualizarRascunho();
        }});

        function limparRascunho() {{
          rascunhoPts = [];
          atualizarRascunho();
        }}

        function copiarPontos() {{
          const el = document.getElementById('txt-pontos');
          if (!el.value) return;
          if (navigator.clipboard && navigator.clipboard.writeText) {{
            navigator.clipboard.writeText(el.value);
          }} else {{
            el.select();
            document.execCommand('copy');
          }}
        }}
      </script>
    </body>
    </html>
    """


def validar_telefone_br(valor, permitir_vazio=True):
    """
    Validação estrita de telefone brasileiro:
    - Exige exatamente DDD (2 números) + 9 números = 11 dígitos ((00) 00000-0000).
    Não aceita nenhuma outra quantidade.
    """
    dig = apenas_digitos(valor)
    if not dig:
        if permitir_vazio:
            return True, "", ""
        return False, "Informe o telefone com DDD + 9 números (11 dígitos).", ""
    if len(dig) != 11:
        return (
            False,
            f"Telefone inválido: informe DDD + 9 números, totalizando exatamente 11 dígitos (você digitou {len(dig)}). Ex.: (32) 99999-9999.",
            dig,
        )
    return True, "", dig


def normalizar_espacos(texto):
    return re.sub(r"\s+", " ", str(texto or "").strip())


# ============================================================================
# MOTOR DE CORREÇÃO ORTOGRÁFICA (ACENTOS + LETRAS FALTANDO/TROCADAS)
# E CAPITALIZAÇÃO AUTOMÁTICA DA PRIMEIRA PALAVRA DIGITADA
# ============================================================================
_SIGLAS_PRESERVAR_ORTO = {
    "CAR", "ITR", "CCIR", "CAF", "DAP", "CNH", "RG", "CPF", "CNPJ", "CIB", "NIRF",
    "MG", "SP", "RJ", "ES", "BA", "GO", "PR", "SC", "RS", "MT", "MS", "DF",
    "BB", "CEF", "SICOOB", "CRESOL", "SICREDI", "BNDES", "BACEN", "CMN", "MCR",
    "PRONAF", "PRONAMP", "PNCF", "PCA", "CPR", "INOVAGRO", "MODERFROTA", "PROIRRIGA",
    "RENOVAGRO", "SICOR", "SICAR", "SCR", "LGPD", "CEMIG", "COPASA", "INCRA",
    "CREA", "SEF", "SEMAD", "IGAM", "IBGE", "MDA", "APP", "PRA", "RL", "NF",
    "NFE", "NFP", "DANFE", "CND", "GPS", "FIV", "ILPF", "OS", "PDF", "KML", "KMZ",
    "UTM", "SIRGAS", "WGS", "VBP", "RBA", "UF", "CEP", "KM", "HA", "CV", "HP",
    "LTDA", "ME", "EPP", "MEI", "SA", "SC", "SCS", "KG", "UN", "CX", "M2", "M3",
}

# Correções exatas de palavras sem acento ou com erros de digitação muito frequentes (PT-BR + Crédito Rural / Café)
_MAPA_ACENTOS_E_ERROS_EXATOS = {
    # Palavras comuns PT-BR (sem ambiguidade)
    "nao": "não", "sao": "são", "entao": "então", "porem": "porém", "tambem": "também",
    "alem": "além", "alguem": "alguém", "ninguem": "ninguém", "ate": "até", "apos": "após",
    "atraves": "através", "ja": "já", "so": "só", "voce": "você", "voces": "vocês",
    "estao": "estão", "serao": "serão", "sera": "será", "tera": "terá", "fara": "fará",
    "podera": "poderá", "devera": "deverá", "precisara": "precisará", "ficara": "ficará",
    "mes": "mês", "tres": "três", "sabado": "sábado", "terca": "terça",
    "proximo": "próximo", "proxima": "próxima", "proximos": "próximos", "proximas": "próximas",
    "ultimo": "último", "ultima": "última", "ultimos": "últimos", "ultimas": "últimas",
    "unico": "único", "unica": "única", "unicos": "únicos", "unicas": "únicas",
    "proprio": "próprio", "propria": "própria", "proprios": "próprios", "proprias": "próprias",
    "medio": "médio", "medios": "médios", "medias": "médias",
    "publico": "público", "publica": "pública", "publicos": "públicos", "publicas": "públicas",
    "tecnico": "técnico", "tecnica": "técnica", "tecnicos": "técnicos", "tecnicas": "técnicas",
    "pratico": "prático", "pratica": "prática", "basico": "básico", "basica": "básica",
    "fisico": "físico", "fisica": "física", "juridico": "jurídico", "juridica": "jurídica",
    "economico": "econômico", "economica": "econômica", "eletronico": "eletrônico", "eletronica": "eletrônica",
    "eletrico": "elétrico", "eletrica": "elétrica", "mecanico": "mecânico", "mecanica": "mecânica",
    "hidraulico": "hidráulico", "hidraulica": "hidráulica", "organico": "orgânico", "organica": "orgânica",
    "automatico": "automático", "automatica": "automática", "agronomico": "agronômico", "agronomica": "agronômica",
    "metalico": "metálico", "metalica": "metálica", "plastico": "plástico", "domestico": "doméstico",
    "energetico": "energético", "energetica": "energética", "genetico": "genético", "genetica": "genética",
    "analitico": "analítico", "critico": "crítico", "critica": "crítica", "historico": "histórico",
    "especifico": "específico", "especifica": "específica", "geografico": "geográfico", "topografico": "topográfico",
    "hidrico": "hídrico", "hidrica": "hídrica", "climatico": "climático", "biologico": "biológico",
    "numero": "número", "numeros": "números", "codigo": "código", "codigos": "códigos",
    "periodo": "período", "periodos": "períodos", "duvida": "dúvida", "duvidas": "dúvidas",
    "familia": "família", "familias": "famílias", "area": "área", "areas": "áreas",
    "agua": "água", "aguas": "águas", "arvore": "árvore", "arvores": "árvores",
    "praca": "praça", "regiao": "região", "regioes": "regiões", "uniao": "união",
    "cartao": "cartão", "cartoes": "cartões", "orgao": "órgão", "orgaos": "órgãos",
    "onus": "ônus", "bonus": "bônus", "modulo": "módulo", "modulos": "módulos",
    "calculo": "cálculo", "calculos": "cálculos", "titulo": "título", "titulos": "títulos",
    "vinculo": "vínculo", "vinculos": "vínculos", "perimetro": "perímetro", "perimetros": "perímetros",
    "quilometro": "quilômetro", "quilometros": "quilômetros", "nivel": "nível", "niveis": "níveis",
    "movel": "móvel", "moveis": "móveis", "imovel": "imóvel", "imoveis": "imóveis",
    "automovel": "automóvel", "automoveis": "automóveis", "combustivel": "combustível", "combustiveis": "combustíveis",
    "responsavel": "responsável", "responsaveis": "responsáveis", "disponivel": "disponível", "disponiveis": "disponíveis",
    "possivel": "possível", "impossivel": "impossível", "compativel": "compatível", "incompativel": "incompatível",
    "legivel": "legível", "ilegivel": "ilegível", "financiavel": "financiável", "financiaveis": "financiáveis",
    "sustentavel": "sustentável", "agricultavel": "agricultável", "renovavel": "renovável",
    "variavel": "variável", "provavel": "provável", "viavel": "viável", "favoravel": "favorável",
    "servico": "serviço", "servicos": "serviços", "comercio": "comércio", "consorcio": "consórcio",
    "negocio": "negócio", "negocios": "negócios", "socio": "sócio", "socia": "sócia", "socios": "sócios",
    "beneficio": "benefício", "beneficios": "benefícios", "exercicio": "exercício", "inicio": "início",
    "oficio": "ofício", "domicilio": "domicílio", "auxilio": "auxílio", "convenio": "convênio",
    "patrimonio": "patrimônio", "matrimonio": "matrimônio", "predio": "prédio", "remedio": "remédio",
    "previo": "prévio", "previa": "prévia", "obvio": "óbvio", "terreo": "térreo", "aereo": "aéreo",
    "oleo": "óleo", "endereco": "endereço", "enderecos": "endereços", "municipio": "município", "municipios": "municípios",
    "escritorio": "escritório", "escritorios": "escritórios", "cartorio": "cartório", "cartorios": "cartórios",
    "relatorio": "relatório", "relatorios": "relatórios", "laboratorio": "laboratório", "reservatorio": "reservatório",
    "territorio": "território", "provisorio": "provisório", "acessorio": "acessório", "acessorios": "acessórios",
    "conjuge": "cônjuge", "conjuges": "cônjuges", "licenca": "licença", "licencas": "licenças",
    "diferenca": "diferença", "diferencas": "diferenças", "cobranca": "cobrança", "mudanca": "mudança",
    "seguranca": "segurança", "heranca": "herança", "balanca": "balança", "balanco": "balanço",
    "orcamento": "orçamento", "orcamentos": "orçamentos", "espacamento": "espaçamento", "espacamentos": "espaçamentos",
    "acrescimo": "acréscimo", "acrescimos": "acréscimos", "debito": "débito", "debitos": "débitos",
    "credito": "crédito", "creditos": "créditos", "matricula": "matrícula", "matriculas": "matrículas",
    "certidao": "certidão", "certidoes": "certidões", "previsao": "previsão", "revisao": "revisão",
    "divisao": "divisão", "decisao": "decisão", "comissao": "comissão", "emissao": "emissão",
    "cessao": "cessão", "concessao": "concessão", "sucessao": "sucessão", "impressao": "impressão",
    "supressao": "supressão", "pensao": "pensão", "extensao": "extensão", "suspensao": "suspensão",
    "dimensao": "dimensão", "atencao": "atenção", "intencao": "intenção", "retencao": "retenção",
    "obtencao": "obtenção", "isencao": "isenção", "convencao": "convenção", "intervencao": "intervenção",
    "prevencao": "prevenção", "manutencao": "manutenção", "contencao": "contenção",
    "funcao": "função", "funcoes": "funções", "opcao": "opção", "opcoes": "opções",
    "excecao": "exceção", "recepcao": "recepção", "inspecao": "inspeção", "protecao": "proteção",
    "correcao": "correção", "direcao": "direção", "selecao": "seleção", "secao": "seção",
    "execucao": "execução", "solucao": "solução", "resolucao": "resolução", "devolucao": "devolução",
    "distribuicao": "distribuição", "contribuicao": "contribuição", "substituicao": "substituição",
    "constituicao": "constituição", "instituicao": "instituição", "instituicoes": "instituições",
    "construcao": "construção", "reconstrucao": "reconstrução", "instrucao": "instrução",
    "producao": "produção", "reducao": "redução", "reproducao": "reprodução", "conducao": "condução",
    # Sufixos -ário/-ária explícitos (sem risco de alterar verbos como 'faria', 'daria', 'varia')
    "proprietario": "proprietário", "proprietaria": "proprietária", "proprietarios": "proprietários",
    "arrendatario": "arrendatário", "arrendataria": "arrendatária", "comodatario": "comodatário",
    "beneficiario": "beneficiário", "beneficiaria": "beneficiária", "bancario": "bancário", "bancaria": "bancária",
    "agrario": "agrário", "agraria": "agrária", "veterinario": "veterinário", "veterinaria": "veterinária",
    "maquinario": "maquinário", "maquinarios": "maquinários", "inventario": "inventário",
    "salario": "salário", "salarios": "salários", "horario": "horário", "diario": "diário", "diaria": "diária",
    "necessario": "necessário", "necessaria": "necessária", "necessarios": "necessários", "necessarias": "necessárias",
    "obrigatorio": "obrigatório", "obrigatoria": "obrigatória", "obrigatorios": "obrigatórios",
    "fiduciario": "fiduciário", "fiduciaria": "fiduciária", "solidario": "solidário", "solidaria": "solidária",
    "temporario": "temporário", "temporaria": "temporária", "secundario": "secundário", "primario": "primário",
    "unitario": "unitário", "imobiliario": "imobiliário", "imobiliaria": "imobiliária",
    "previdenciario": "previdenciário", "tributario": "tributário", "orcamentario": "orçamentário",
    "agropecuario": "agropecuário", "agropecuaria": "agropecuária", "pecuario": "pecuário", "pecuaria": "pecuária",
    "funcionario": "funcionário", "funcionaria": "funcionária", "funcionarios": "funcionários",
    "empresario": "empresário", "calcario": "calcário", "utilitario": "utilitário", "utilitaria": "utilitária",
    # Vocabulário Rural, Café, Propriedades e Minas Gerais
    "cafe": "café", "cafes": "cafés", "arabica": "arábica", "catuai": "catuaí", "catucai": "catucaí",
    "acaia": "acaiá", "topazio": "topázio", "paraiso": "paraíso", "guara": "guará", "obata": "obatã",
    "sitio": "sítio", "sitios": "sítios", "chacara": "chácara", "chacaras": "chácaras",
    "estancia": "estância", "colonia": "colônia", "varzea": "várzea",
    "corrego": "córrego", "corregos": "córregos", "ribeirao": "ribeirão", "espigao": "espigão",
    "capao": "capão", "sertao": "sertão", "poco": "poço", "pocos": "poços", "acude": "açude",
    "pivo": "pivô", "pes": "pés", "pe": "pé", "grao": "grão", "graos": "grãos",
    "racao": "ração", "racoes": "rações", "feijao": "feijão", "algodao": "algodão",
    "limao": "limão", "mamao": "mamão", "melao": "melão", "maracuja": "maracujá", "pessego": "pêssego",
    "acucar": "açúcar", "hortalica": "hortaliça", "hortalicas": "hortaliças",
    "agricola": "agrícola", "agricolas": "agrícolas", "avicola": "avícola", "suino": "suíno", "suinos": "suínos",
    "laticinio": "laticínio", "laticinios": "laticínios", "agroindustria": "agroindústria", "industria": "indústria",
    "maquina": "máquina", "maquinas": "máquinas", "veiculo": "veículo", "veiculos": "veículos",
    "caminhao": "caminhão", "caminhoes": "caminhões", "galpao": "galpão", "galpoes": "galpões",
    "barracao": "barracão", "barracoes": "barracões", "portao": "portão", "portoes": "portões",
    "mourao": "mourão", "mouroes": "mourões", "talhao": "talhão", "talhoes": "talhões",
    "armazem": "armazém", "armazens": "armazéns", "rocadeira": "roçadeira", "derricadeira": "derriçadeira",
    "fosforo": "fósforo", "potassio": "potássio", "nitrogenio": "nitrogênio", "calcio": "cálcio",
    "magnesio": "magnésio", "aluminio": "alumínio", "manganes": "manganês", "silicio": "silício",
    "coracao": "coração", "furacao": "furacão", "macacao": "macacão", "balcao": "balcão",
    "vulcao": "vulcão", "falcao": "falcão", "faccao": "facção",
    # Nomes próprios brasileiros clássicos sem acento (seguros também em campos de nome)
    "joao": "joão", "jose": "josé", "antonio": "antônio", "sebastiao": "sebastião",
    "conceicao": "conceição", "inacio": "inácio", "marcio": "márcio", "fabio": "fábio",
    "flavio": "flávio", "sergio": "sérgio", "claudio": "cláudio", "cesar": "césar",
    "andre": "andré", "vinicius": "vinícius", "caue": "cauê", "luiz": "luiz",
    "fatima": "fátima", "lucia": "lúcia", "vitoria": "vitória", "valeria": "valéria",
    "monica": "mônica", "sonia": "sônia", "celia": "célia", "ines": "inês", "gloria": "glória",
    "maria": "maria", "marcos": "marcos", "julio": "júlio", "julia": "júlia",
    "mario": "mário", "dario": "dário", "otavio": "otávio", "savio": "sávio",
    "lucio": "lúcio", "rodrigo": "rodrigo", "beatriz": "beatriz", "helio": "hélio",
    "celio": "célio", "nelio": "nélio", "enio": "ênio", "espirito": "espírito",
    # Erros de digitação comuns (letras faltando / trocadas)
    "propietario": "proprietário", "propietaria": "proprietária", "propiedade": "propriedade",
    "prorpiedade": "propriedade", "propredade": "propriedade", "fazeda": "fazenda",
    "faznda": "fazenda", "fazend": "fazenda", "chacra": "chácara", "chaacara": "chácara",
    "corego": "córrego", "lavura": "lavoura", "lavroa": "lavoura", "lavour": "lavoura",
    "catui": "catuaí", "catua": "catuaí", "arabca": "arábica", "mundonovo": "mundo novo",
    "varidade": "variedade", "varidades": "variedades", "variedde": "variedade", "varieddes": "variedades",
    "espcamento": "espaçamento", "espacmento": "espaçamento", "espaçamnto": "espaçamento",
    "colheta": "colheita", "colhita": "colheita", "prodcao": "produção", "produco": "produção",
    "prodcão": "produção", "prevsao": "previsão",
    "trtor": "trator", "tratror": "trator", "caminhonte": "caminhonete", "caminhonet": "caminhonete",
    "camionete": "caminhonete", "pulvrizador": "pulverizador", "pulverisador": "pulverizador",
    "benefciamento": "beneficiamento", "beneficiamnto": "beneficiamento",
    "adubcao": "adubação", "adubaco": "adubação", "irrigcao": "irrigação", "irrigaco": "irrigação",
    "pulverizcao": "pulverização", "construco": "construção", "constrcao": "construção",
    "observcao": "observação", "observaco": "observação", "obsevacao": "observação",
    "documeto": "documento", "documetos": "documentos", "docmento": "documento", "docmentos": "documentos",
    "documntacao": "documentação", "pendenia": "pendência", "pendecia": "pendência", "pendecias": "pendências",
    "matrcula": "matrícula", "matricla": "matrícula", "matricul": "matrícula",
    "orcmento": "orçamento", "orcamnto": "orçamento", "orçamnto": "orçamento",
    "endeco": "endereço", "enderec": "endereço", "enderco": "endereço",
    "muncipio": "município", "municpio": "município",
    "arrendamnto": "arrendamento", "arendamento": "arrendamento", "arrendmento": "arrendamento",
    "comodto": "comodato", "comdato": "comodato", "parceri": "parceria", "paceria": "parceria",
    "garntia": "garantia", "garanta": "garantia", "hipteca": "hipoteca", "hipotca": "hipoteca",
    "propost": "proposta", "proosta": "proposta", "prposta": "proposta",
    "cooperatva": "cooperativa", "coperativa": "cooperativa", "gernte": "gerente", "grente": "gerente",
    "agnca": "agência", "agncia": "agência", "clinte": "cliente", "cliete": "cliente",
    "produtr": "produtor", "prdotor": "produtor", "prodto": "produto",
    "atualizdo": "atualizado", "atualizda": "atualizada", "atualisado": "atualizado", "atualisada": "atualizada",
    "faltndo": "faltando", "aguardndo": "aguardando", "agurdando": "aguardando",
    "envido": "enviado", "envida": "enviada", "aprovdo": "aprovado", "reprovdo": "reprovado",
    "recepdo": "recepado", "recepda": "recepada", "esqueletamnto": "esqueletamento", "esquelamento": "esqueletamento",
    "calgem": "calagem", "gessgem": "gessagem", "pastgem": "pastagem", "silgem": "silagem",
    "aposentdoria": "aposentadoria", "aposentadoira": "aposentadoria", "alugul": "aluguel",
    "trnsporte": "transporte", "prestcao": "prestação", "servco": "serviço", "comrcio": "comércio",
    "palvra": "palavra", "aplava": "palavra", "aplavra": "palavra", "difita": "digitada", "digitda": "digitada",
    "errda": "errada", "informcao": "informação", "informaco": "informação",
    "avaliaco": "avaliação", "avalicao": "avaliação", "declaraco": "declaração", "declarcao": "declaração",
    "regularizcao": "regularização", "regularisacao": "regularização", "autorizcao": "autorização",
    "autorisacao": "autorização", "verificcao": "verificação", "confirmcao": "confirmação",
    "solicitcao": "solicitação", "opercao": "operação", "situaco": "situação", "situcao": "situação",
    "condico": "condição", "relcao": "relação", "descrico": "descrição", "manutncao": "manutenção",
    "renovcao": "renovação", "formcao": "formação", "implantcao": "implantação",
    "comercializcao": "comercialização", "industrializcao": "industrialização",
    "contabilidde": "contabilidade", "contabildade": "contabilidade", "escritrio": "escritório",
    "cartrio": "cartório", "avalist": "avalista", "avalsta": "avalista", "conjuuge": "cônjuge",
    "casamnto": "casamento", "identidde": "identidade", "comprovnte": "comprovante",
    "residncia": "residência", "residnca": "residência",
    "motociclet": "motocicleta", "implement": "implemento", "equipamnto": "equipamento",
    "equipamntos": "equipamentos", "benfeitoras": "benfeitorias",
    "fotovoltaco": "fotovoltaico", "artesian": "artesiano", "barrgem": "barragem",
    "armazm": "armazém", "secadr": "secador", "lavadr": "lavador", "terreir": "terreiro",
    "ordenhdeira": "ordenhadeira", "resfriadr": "resfriador", "bezer": "bezerro",
    "novilh": "novilha", "bovin": "bovino", "vacin": "vacina", "medicamnto": "medicamento",
}

# Vocabulário curado para correção aproximada (distância Damerau-Levenshtein = 1) de palavras com letras faltando/trocadas
_VOCAB_FUZZY_BASE = sorted({
    "propriedade", "propriedades", "proprietário", "proprietária", "arrendamento", "arrendatário",
    "comodato", "comodatário", "parceria", "parceiro", "posseiro", "fazenda", "sítio", "chácara",
    "estância", "córrego", "ribeirão", "localidade", "comunidade", "município", "endereço", "bairro",
    "lavoura", "lavouras", "cafeeiro", "cafezal", "catuaí", "catucaí", "acaiá", "topázio", "paraíso",
    "bourbon", "arábica", "conilon", "variedade", "variedades", "espaçamento", "idade", "talhão",
    "talhões", "colheita", "produção", "previsão", "produtividade", "hectares", "alqueires", "sacas",
    "plantio", "replantio", "reforma", "recepado", "recepada", "esqueletamento", "decote", "poda",
    "adubação", "calagem", "gessagem", "corretivo", "corretivos", "fertilizante", "fertilizantes",
    "defensivo", "defensivos", "herbicida", "fungicida", "inseticida", "pulverização", "pulverizador",
    "irrigação", "gotejamento", "aspersão", "fertirrigação", "barragem", "reservatório", "artesiano",
    "trator", "colheitadeira", "colhedora", "derriçadeira", "roçadeira", "plantadeira", "semeadeira",
    "carreta", "implemento", "implementos", "equipamento", "equipamentos", "máquina", "máquinas",
    "maquinário", "veículo", "veículos", "caminhonete", "caminhão", "motocicleta", "utilitário",
    "secador", "lavador", "terreiro", "galpão", "barracão", "armazém", "tulha", "balança", "curral",
    "ordenhadeira", "resfriador", "tanque", "cerca", "benfeitoria", "benfeitorias", "construção",
    "ampliação", "modernização", "manutenção", "beneficiamento", "torrefação", "armazenagem",
    "pecuária", "leiteira", "pastagem", "pastagens", "silagem", "ração", "suplementação", "vacinas",
    "medicamentos", "sanidade", "matrizes", "reprodutores", "bezerros", "novilhas", "rebanho",
    "fotovoltaico", "energia", "solar", "biodigestor", "estufa", "agricultura", "agropecuária",
    "crédito", "custeio", "investimento", "comercialização", "industrialização", "consórcio",
    "proposta", "orçamento", "projeto", "planilha", "garantia", "hipoteca", "alienação", "fiduciária",
    "penhor", "avalista", "coobrigado", "cônjuge", "casamento", "identidade", "comprovante",
    "residência", "matrícula", "certidão", "inteiro", "cartório", "registro", "averbação", "escritura",
    "contrato", "aditivo", "renovação", "regularização", "retificação", "inscrição", "cadastro",
    "ambiental", "reserva", "licença", "dispensa", "outorga", "contabilidade", "escritório",
    "cooperativa", "agência", "gerente", "banco", "instituição", "financeira", "documento",
    "documentos", "documentação", "pendência", "pendências", "observação", "observações",
    "informação", "informações", "declaração", "autorização", "avaliação", "aprovação",
    "protocolo", "protocolar", "liberação", "pagamento", "parcela", "parcelas", "carência",
    "desconto", "acréscimo", "honorários", "recibo", "faturamento", "patrimônio", "patrimonial",
    "balanço", "inventário", "aposentadoria", "pensão", "salário", "aluguel", "comércio",
    "transporte", "prestação", "serviço", "serviços", "atualizado", "atualizada", "aguardando",
    "faltando", "enviado", "enviada", "enviar", "assinar", "assinado", "assinada", "assinatura",
    "conferir", "conferido", "verificado", "aprovado", "aprovada", "reprovado", "pendente",
    "correto", "correta", "vigente", "vencido", "vencida", "próximo", "próxima", "semana",
    "produtor", "produtora", "cliente", "solicitado", "solicitou", "confirmar", "precisa",
    "necessário", "obrigatório", "disponível", "responsável", "compatível", "legível",
})

# Palavras válidas comuns em português que NUNCA devem ser alteradas por busca aproximada
_PALAVRAS_VALIDAS_EXTRA = {
    "acesso", "acima", "agora", "ainda", "ajuda", "algum", "alguma", "alguns", "além", "amarelo",
    "amarela", "ambos", "amigo", "amplo", "anexo", "anexos", "anual", "antes", "apenas", "apoio",
    "após", "arara", "arroz", "assim", "ativo", "ativa", "atual", "autor", "baixo", "baixa",
    "barra", "basta", "batata", "beira", "belo", "bela", "bens", "bicho", "bloco", "borda",
    "branco", "branca", "breve", "bruto", "bruta", "busca", "cabra", "cacho", "caixa", "calda",
    "campo", "cana", "canal", "canto", "capaz", "capim", "carga", "carne", "carro", "carta",
    "casal", "casca", "causa", "cedro", "centro", "cerca", "certo", "certa", "cesta",
    "chave", "chefe", "chega", "cheio", "cheia", "chuva", "ciclo", "cidade", "cinco", "cinza",
    "claro", "clara", "clima", "cobra", "cobre", "coisa", "colhe", "colher", "combo", "comer",
    "comum", "conta", "copia", "corda", "corpo", "corte", "costa", "couro", "coxa", "crise",
    "culto", "cultura", "custo", "custos", "dados", "danos", "datas", "deixa", "delta", "dente",
    "depois", "desde", "desse", "dessa", "deste", "desta", "devem", "dever", "diante", "dicas",
    "dieta", "digita", "digno", "direto", "disco", "disso", "disto", "dizer", "dobra", "dobro",
    "doce", "donos", "doses", "dupla", "duplo", "durar", "entre", "envio", "equipe", "erros",
    "escala", "estar", "estas", "estes", "estou", "etapa", "etapas", "exame", "exato", "exige",
    "exigir", "extra", "extras", "faixa", "falta", "faria", "farto", "fases", "fator", "fatos",
    "favor", "fazer", "feira", "feito", "feita", "feno", "ferro", "festa", "fibra", "ficar",
    "ficou", "filha", "filho", "final", "firma", "firme", "fixar", "fixos", "flora", "fluxo",
    "foco", "folha", "fonte", "foram", "força", "forma", "forno", "forte", "fotos", "fraco",
    "frase", "freio", "frete", "frente", "frio", "frota", "fruta", "fruto", "fundo", "fungo",
    "furos", "futuro", "gado", "galho", "ganha", "ganho", "garra", "gasto", "gastos", "geral",
    "gerar", "gesso", "girar", "gleba", "glebas", "gordo", "gosto", "grade", "grama", "grande",
    "grandes", "granja", "graus", "grave", "grupo", "guarda", "guias", "haver", "havia", "horas",
    "horta", "icatu", "ideia", "igual", "ilhas", "impor", "indica", "inicia", "insumo", "insumos",
    "irmão", "isento", "itens", "jardim", "jeito", "jovem", "junto", "junta", "juros", "justo",
    "justa", "lados", "lagoa", "lança", "largo", "larga", "lata", "laudo", "lavar", "lazer",
    "legal", "leite", "leito", "lento", "leste", "letra", "levar", "leves", "lidar", "ligar",
    "limpa", "limpo", "linda", "lindo", "linha", "linhas", "lista", "litro", "litros", "livre",
    "livro", "local", "locar", "logar", "lojas", "lombo", "longe", "longo", "longa", "lotes",
    "lucro", "lugar", "lutar", "macho", "macio", "macro", "maduro", "maior", "malha", "manga",
    "manhã", "manso", "manta", "manter", "mapas", "marca", "marco", "margem", "massa", "matas",
    "mato", "meado", "medir", "meios", "melhor", "menor", "menos", "mente", "meses", "mesma",
    "mesmo", "metas", "metro", "metros", "mexer", "micro", "milho", "minas", "minha", "misto",
    "mista", "moeda", "moega", "moer", "molde", "molho", "monte", "morar", "morro", "morte",
    "morto", "motor", "motos", "mover", "mudar", "mudas", "muito", "muita", "multa", "mundo",
    "muros", "nasce", "natal", "nativo", "nativa", "negar", "negro", "negra", "neles", "nelas",
    "nenhum", "nesse", "nessa", "neste", "nesta", "netos", "nisso", "nisto", "nobre", "noite",
    "nomes", "norma", "normas", "norte", "nossa", "nosso", "notas", "notar", "novas", "novos",
    "nunca", "nuvem", "obras", "obter", "oeste", "olhar", "olhos", "ontem", "optar", "ordem",
    "orla", "ótimo", "outro", "outra", "outros", "outras", "ouvir", "ovino", "pacto", "pagar",
    "pagos", "pagas", "paiol", "papel", "parar", "pardo", "parede", "parte", "partes", "partir",
    "passo", "pasta", "pasto", "pastos", "pátio", "pausa", "pauta", "peças", "pedir", "pedra",
    "pegar", "peixe", "pelas", "pelos", "pensa", "perda", "perde", "perna", "perto", "pesar",
    "pesca", "pesos", "picos", "pilha", "pinho", "pinta", "piora", "pique", "pisar", "pisos",
    "pista", "placa", "plana", "plano", "planta", "plantas", "pleno", "plena", "pneus", "podar",
    "podem", "poder", "podia", "ponto", "pontos", "porca", "porco", "porta", "porte", "porto",
    "possa", "posse", "posso", "posta", "poste", "posto", "pouco", "pouca", "poupa", "pousa",
    "pouso", "prado", "praga", "pragas", "prata", "prato", "prazo", "prazos", "preço", "preços",
    "prego", "presa", "preso", "preta", "preto", "prevê", "prima", "primo", "prior", "prova",
    "prumo", "puder", "pular", "pulso", "puxar", "quais", "quase", "queda", "queijo", "queima",
    "quero", "quilo", "quina", "quita", "quite", "raças", "raios", "raízes", "ralar", "ramal",
    "ramos", "rampa", "rancho", "raras", "raros", "raspa", "razão", "reais", "recém", "redes",
    "redor", "regar", "regra", "regras", "relva", "renda", "rendas", "rende", "rente", "repor",
    "resta", "resto", "retas", "reter", "reúne", "rever", "ricas", "ricos", "rigor", "risco",
    "ritmo", "roçar", "roças", "rocha", "rodar", "rodas", "rolar", "rolos", "rompe", "ronda",
    "rosca", "rotas", "rotor", "roubo", "roupa", "rubi", "rubis", "rubro", "ruela", "ruído",
    "ruína", "ruins", "rumos", "rural", "rurais", "saber", "sabia", "sabor", "sacar", "sacos",
    "sadio", "safra", "safras", "saiba", "saída", "saindo", "salas", "saldo", "salta", "salto",
    "salva", "salvo", "sanar", "santo", "santa", "saque", "sarar", "saúde", "seara", "secar",
    "secas", "secos", "sedes", "segue", "seiva", "sejam", "selar", "selos", "selva", "semente",
    "sementes", "senão", "sendo", "senha", "senso", "senta", "sente", "serem", "seres", "seria",
    "série", "sério", "serra", "serro", "serve", "setor", "setores", "sexta", "sexto", "sido",
    "sigla", "signo", "silos", "silva", "sinal", "sobre", "sobra", "sojas", "solar", "solda",
    "solos", "solta", "solto", "somar", "somas", "somos", "sonda", "sorte", "soube", "sousa",
    "souza", "suave", "subir", "sucos", "sugar", "suíno", "sulco", "sulcos", "sumir", "super",
    "supor", "surge", "susto", "sutil", "tábua", "talão", "talha", "talho", "tampa", "tanta",
    "tanto", "tapar", "tarde", "taxar", "taxas", "tecer", "tecla", "telas", "telha", "telhas",
    "temas", "temer", "temos", "tempo", "tempos", "tenda", "tende", "tendo", "tenha", "tenho",
    "tenta", "tento", "terço", "terem", "teria", "termo", "termos", "terra", "terras", "testa",
    "teste", "texto", "textos", "tidas", "tidos", "tijolo", "tinta", "tinto", "tirar", "tiras",
    "tiver", "tocar", "todas", "todos", "toldo", "tomar", "tomba", "tombo", "tonel", "topar",
    "toque", "torna", "torno", "torra", "torre", "torta", "torto", "total", "touro", "traço",
    "traga", "trago", "trama", "trará", "trata", "trato", "trava", "trave", "treco", "trema",
    "trena", "trens", "trevo", "treze", "trigo", "trios", "troca", "troco", "tropa", "trote",
    "tubos", "tulha", "turbo", "turma", "turno", "tutor", "ultra", "úmida", "úmido", "unida",
    "unido", "untar", "ureia", "usada", "usado", "usava", "usina", "usual", "úteis", "vacas",
    "vagar", "vagas", "vagem", "valas", "valem", "valer", "vales", "valia", "valor", "valores",
    "vamos", "vapor", "varal", "varar", "varas", "varia", "varre", "vasos", "vasta", "vasto",
    "vazar", "vazia", "vazio", "vazão", "vedar", "velar", "velha", "velho", "veloz", "vemos",
    "vence", "venda", "vendas", "vende", "vendo", "venha", "venho", "venta", "vento", "verão",
    "verba", "verde", "verem", "veria", "verme", "versa", "verso", "verte", "veste", "vetar",
    "vezes", "viaja", "viagem", "viana", "vício", "vidas", "vídeo", "vidro", "viela", "viera",
    "vigas", "vigia", "vigor", "vilas", "vimos", "vinda", "vindo", "vinha", "vinho", "vinte",
    "viram", "virão", "virar", "virei", "virem", "viria", "visão", "visar", "visita", "vista",
    "visto", "vital", "viúva", "viúvo", "vivam", "vivas", "vivem", "viver", "vivia", "vivos",
    "voada", "voado", "vocal", "volta", "volte", "volto", "volts", "vossa", "vosso", "votar",
    "votos", "vozes", "xisto", "zelar", "zerar", "zeros", "zinco", "zonas",
    "vermelho", "vermelha", "amarelo", "amarela", "novo", "nova", "velho", "velha", "tupi",
    "oeiras", "siriema", "sarchimor", "maragogipe", "geisha", "pacamara", "laurina", "rubi",
    "verificar", "confirmar", "atualizar", "analisar", "solicitar", "esquecer", "entregar",
    "encaminhar", "aguardar", "receber", "assinar", "anexar", "enviar", "corrigir", "validar",
    "aprovar", "reprovar", "protocolar", "regularizar", "retificar", "cadastrar", "consultar",
    "importar", "demarcar", "plantar", "colher", "adubar", "pulverizar", "irrigar", "construir",
    "reformar", "comprar", "vender", "financiar", "contratar", "arrendar", "quitar", "renovar",
    "substituir", "incluir", "excluir", "alterar", "salvar", "imprimir", "baixar", "conferir",
    "informar", "declarar", "comprovar", "avaliar", "enquadrar", "calcular", "estimar", "prever",
    "produzir", "armazenar", "beneficiar", "comercializar", "industrializar", "finalizar",
}


def _strip_accents_low(txt):
    return "".join(
        c for c in unicodedata.normalize("NFKD", str(txt or "").lower())
        if not unicodedata.combining(c)
    )


# Índices pré-calculados para correção instantânea (< 0,2 ms por frase)
_VOCAB_FUZZY_MAP = {_strip_accents_low(w): w for w in _VOCAB_FUZZY_BASE}
_PALAVRAS_VALIDAS_ASCII = (
    set(_VOCAB_FUZZY_MAP.keys())
    | {_strip_accents_low(w) for w in _PALAVRAS_VALIDAS_EXTRA}
    | {_strip_accents_low(w) for w in _MAPA_ACENTOS_E_ERROS_EXATOS.values()}
)


def _damerau_levenshtein_max2(a, b):
    """Calcula distância Damerau-Levenshtein (inserção, remoção, troca ou transposição adjacente) com corte rápido > 2."""
    la, lb = len(a), len(b)
    if abs(la - lb) > 2:
        return 3
    if a == b:
        return 0
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        row_min = 99
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            val = min(
                d[i - 1][j] + 1,
                d[i][j - 1] + 1,
                d[i - 1][j - 1] + cost,
            )
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                val = min(val, d[i - 2][j - 2] + 1)
            d[i][j] = val
            if val < row_min:
                row_min = val
        if row_min > 2:
            return 3
    return d[la][lb]


def _aplicar_caixa_original(palavra_orig, palavra_corr):
    """Preserva CAIXA ALTA ou Inicial Maiúscula da palavra original ao aplicar a correção."""
    if not palavra_orig or not palavra_corr:
        return palavra_corr
    if len(palavra_orig) >= 2 and palavra_orig.isupper():
        return palavra_corr.upper()
    if palavra_orig[0].isupper():
        return palavra_corr[0].upper() + palavra_corr[1:]
    return palavra_corr


def _corrigir_token_ptbr(token, permitir_fuzzy=True):
    """Corrige uma única palavra: 1) mapa exato de acentos/typos; 2) regras de sufixo; 3) fuzzy seguro."""
    if not token or len(token) < 2:
        return token
    if any(ch.isdigit() for ch in token):
        return token
    if token.isupper() and (token in _SIGLAS_PRESERVAR_ORTO or len(token) <= 4):
        return token

    low = token.lower()
    low_ascii = _strip_accents_low(low)

    # 1. Correção exata (acentos faltando e erros comuns conhecidos)
    if low in _MAPA_ACENTOS_E_ERROS_EXATOS:
        return _aplicar_caixa_original(token, _MAPA_ACENTOS_E_ERROS_EXATOS[low])
    if low_ascii != low:
        return token
    if low_ascii in _MAPA_ACENTOS_E_ERROS_EXATOS:
        return _aplicar_caixa_original(token, _MAPA_ACENTOS_E_ERROS_EXATOS[low_ascii])

    # 2. Regras morfológicas seguras de acentuação em PT-BR (para palavras sem acento)
    if len(low_ascii) >= 5:
        if re.search(r"[aeiou]cao$", low_ascii):
            return _aplicar_caixa_original(token, low_ascii[:-3] + "ção")
        if re.search(r"[aeiou]coes$", low_ascii):
            return _aplicar_caixa_original(token, low_ascii[:-4] + "ções")
    if len(low_ascii) >= 6:
        if low_ascii.endswith("encia"):
            return _aplicar_caixa_original(token, low_ascii[:-5] + "ência")
        if low_ascii.endswith("encias"):
            return _aplicar_caixa_original(token, low_ascii[:-6] + "ências")
        if low_ascii.endswith("avel") and not low_ascii.endswith("cavel"):
            return _aplicar_caixa_original(token, low_ascii[:-4] + "ável")
        if low_ascii.endswith("aveis"):
            return _aplicar_caixa_original(token, low_ascii[:-5] + "áveis")
        if low_ascii.endswith("ivel"):
            return _aplicar_caixa_original(token, low_ascii[:-4] + "ível")
        if low_ascii.endswith("iveis"):
            return _aplicar_caixa_original(token, low_ascii[:-5] + "íveis")

    # 3. Correção aproximada (letras faltando / trocadas) somente se NÃO for palavra já válida
    if not permitir_fuzzy or len(low_ascii) < 5 or low_ascii in _PALAVRAS_VALIDAS_ASCII:
        return token

    # Distância estrita = 1 (1 letra faltando, 1 sobrando, 1 errada ou 2 adjacentes trocadas)
    # evita falsos positivos entre palavras válidas parecidas (ex.: verificar vs verificado)
    max_dist = 1
    melhor_cand = None
    melhor_dist = max_dist + 1
    empate = False
    eh_infinitivo_valido = len(low_ascii) >= 6 and low_ascii.endswith(("ar", "er", "ir"))

    for cand_ascii, cand_real in _VOCAB_FUZZY_MAP.items():
        if abs(len(cand_ascii) - len(low_ascii)) > max_dist:
            continue
        if eh_infinitivo_valido and not cand_ascii.endswith(low_ascii[-2:]):
            continue
        if cand_ascii[0] != low_ascii[0]:
            if not (len(cand_ascii) >= 2 and len(low_ascii) >= 2 and cand_ascii[0] == low_ascii[1] and cand_ascii[1] == low_ascii[0]):
                continue
        dist = _damerau_levenshtein_max2(low_ascii, cand_ascii)
        if dist <= max_dist:
            if dist < melhor_dist:
                melhor_dist = dist
                melhor_cand = cand_real
                empate = False
            elif dist == melhor_dist:
                empate = True

    if melhor_cand and not empate:
        return _aplicar_caixa_original(token, melhor_cand)
    return token


def capitalizar_primeira_palavra(texto, capitalizar_frases=True):
    """Garante que a primeira letra da primeira palavra digitada (e após ponto/quebra de linha) seja maiúscula."""
    if not texto:
        return ""
    s_txt = str(texto)

    chars = list(s_txt)
    for i, ch in enumerate(chars):
        if ch.isalpha():
            chars[i] = ch.upper()
            break
    s_out = "".join(chars)

    if capitalizar_frases:
        s_out = re.sub(
            r"([.!?]\s+|\n\s*)([a-zà-öø-ÿ])",
            lambda m: m.group(1) + m.group(2).upper(),
            s_out,
        )
    return s_out


def corrigir_ortografia_e_capitalizar(texto, permitir_fuzzy=True, capitalizar_frases=True):
    """
    Aplica correção ortográfica (acentos faltando e letras faltando/trocadas) e coloca
    a primeira palavra digitada com letra maiúscula, preservando quebras de linha,
    e-mails, URLs, siglas e pontuação.
    """
    if texto is None:
        return ""
    bruto = str(texto)
    if not bruto.strip():
        return ""

    linhas_orig = bruto.splitlines()
    linhas_corr = []
    for linha in linhas_orig:
        linha_limpa = re.sub(r"[ \t]+", " ", linha).strip()
        if not linha_limpa:
            linhas_corr.append("")
            continue

        def _subst_palavra(match):
            w = match.group(0)
            ini, fim = match.start(), match.end()
            if (ini > 0 and linha_limpa[ini - 1] in ("@", "/", ".")) or (fim < len(linha_limpa) and linha_limpa[fim] == "@"):
                return w
            return _corrigir_token_ptbr(w, permitir_fuzzy=permitir_fuzzy)

        linha_corr = re.sub(r"[A-Za-zÀ-ÖØ-öø-ÿ]+", _subst_palavra, linha_limpa)
        linhas_corr.append(linha_corr)

    resultado = "\n".join(linhas_corr).strip()
    return capitalizar_primeira_palavra(resultado, capitalizar_frases=capitalizar_frases)


def chave_alfabetica_ptbr(texto):
    """Chave de ordenação alfabética em Português do Brasil (ignora acentos e maiúsculas)."""
    norm = unicodedata.normalize("NFKD", str(texto or "").strip())
    sem_acento = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return sem_acento.lower()


def ordenar_alfabetico_ptbr(itens, manter_no_fim=()):
    """Ordena uma lista em ordem alfabética A–Z (PT-BR), sem duplicar e mantendo itens especiais no final."""
    finais_upper = {str(x).strip().upper() for x in manter_no_fim}
    vistos = set()
    principais = []
    finais = []
    for item in itens:
        txt = str(item or "").strip()
        if not txt:
            continue
        chave = txt.upper()
        if chave in vistos:
            continue
        vistos.add(chave)
        if chave in finais_upper:
            finais.append(txt)
        else:
            principais.append(txt)
    return sorted(principais, key=chave_alfabetica_ptbr) + sorted(finais, key=chave_alfabetica_ptbr)


def num_float_ou_none(valor):
    if valor is None or str(valor).strip() == "":
        return None
    try:
        v = float(valor)
        return v if abs(v) > 1e-9 else None
    except (TypeError, ValueError):
        return None


def num_int_ou_none(valor):
    if valor is None or str(valor).strip() == "":
        return None
    try:
        v = int(float(valor))
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def buscar_cep_online(cep_texto):
    """Consulta o CEP em 3 provedores gratuitos (ViaCEP -> BrasilAPI -> OpenCEP)."""
    dig = apenas_digitos(cep_texto)
    if len(dig) != 8:
        return None

    headers = {"User-Agent": "Mozilla/5.0 (SistemaRegularize/8.0)"}

    for url, modo in [
        (f"https://viacep.com.br/ws/{dig}/json/", "viacep"),
        (f"https://brasilapi.com.br/api/cep/v2/{dig}", "brasilapi"),
        (f"https://opencep.com/v1/{dig}.json", "opencep"),
    ]:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as resp:
                d = json.loads(resp.read().decode("utf-8"))
                if modo == "viacep" and not d.get("erro"):
                    return {
                        "cep": fmt_cep(dig),
                        "rua": (d.get("logradouro") or "").strip(),
                        "bairro": (d.get("bairro") or "").strip(),
                        "cidade": (d.get("localidade") or "").strip(),
                        "uf": (d.get("uf") or "").strip().upper(),
                    }
                if modo == "brasilapi" and d.get("city"):
                    return {
                        "cep": fmt_cep(dig),
                        "rua": (d.get("street") or "").strip(),
                        "bairro": (d.get("neighborhood") or "").strip(),
                        "cidade": (d.get("city") or "").strip(),
                        "uf": (d.get("state") or "").strip().upper(),
                    }
                if modo == "opencep" and d.get("localidade"):
                    return {
                        "cep": fmt_cep(dig),
                        "rua": (d.get("logradouro") or "").strip(),
                        "bairro": (d.get("bairro") or "").strip(),
                        "cidade": (d.get("localidade") or "").strip(),
                        "uf": (d.get("uf") or "").strip().upper(),
                    }
        except Exception:
            continue
    return None


def normalizar_grupo_linha_credito(linha_raw, tipo_servico_raw=""):
    """
    Agrupa linhas de crédito semelhantes/fragmentadas dentro dos grupos unificados:
      1. PRONAF (Agricultura Familiar)
      2. PRONAMP (Médio Produtor Rural) — inclui Moderfrota, Inovagro, PCA, Proirriga, RenovAgro, Industrialização, Comercialização e CPR
      3. CRÉDITO RURAL GERAL (Demais Produtores & Consórcio)
      4. CONTRATOS RURAIS
      5. REGULARIZAÇÃO RURAL (CAR & Cartão do Produtor)
    """
    lin = normalizar_espacos(linha_raw).upper()
    srv = normalizar_espacos(tipo_servico_raw).upper()
    comb = f"{lin} {srv}"

    if lin in {g.upper() for g in GRUPOS_LINHAS_CREDITO_PADRAO}:
        for g in GRUPOS_LINHAS_CREDITO_PADRAO:
            if g.upper() == lin:
                return g

    if "PRONAF" in comb:
        return "1. PRONAF (Agricultura Familiar)"
    if any(k in comb for k in ("PRONAMP", "MODERFROTA", "INOVAGRO", "PCA", "PROIRRIGA", "RENOVAGRO", "INDUSTRIALIZA", "COMERCIALIZA", "CPR")):
        return "2. PRONAMP (Médio Produtor Rural)"
    if any(k in comb for k in ("CRÉDITO RURAL GERAL", "CREDITO RURAL GERAL", "DEMAIS PRODUTORES", "CONSÓRCIO", "CONSORCIO", "EMPRESARIAL")):
        return "3. CRÉDITO RURAL GERAL (Demais Produtores & Consórcio)"
    if "CONTRATO" in comb:
        return "4. CONTRATOS RURAIS"
    if any(k in comb for k in ("REGULARIZA", "CAR -", "CARTÃO DE PRODUTOR", "CARTAO DE PRODUTOR")):
        return "5. REGULARIZAÇÃO RURAL (CAR & Cartão do Produtor)"
    return normalizar_espacos(linha_raw) or "3. CRÉDITO RURAL GERAL (Demais Produtores & Consórcio)"


def formatar_rotulo_modalidade(chave_servico, info_servico, mostrar_grupo=False):
    """Exibe o nome limpo da modalidade sem repetir o prefixo quando já filtrado pela Linha."""
    if not chave_servico:
        return ""
    grupo = (info_servico or {}).get("linha") or ""
    nome_limpo = chave_servico
    for pref in ("PRONAF - ", "PRONAMP - ", "CRÉDITO RURAL GERAL - ", "CONTRATO - "):
        if nome_limpo.startswith(pref):
            nome_limpo = nome_limpo[len(pref):]
            break
    if mostrar_grupo and grupo:
        tag_curta = grupo.split(" (", 1)[0]
        if ". " in tag_curta:
            tag_curta = tag_curta.split(". ", 1)[1]
        return f"[{tag_curta}] {nome_limpo}"
    return nome_limpo


@st.cache_data(ttl=60)
def carregar_listas_auxiliares():
    """Carrega contabilidades e listas do PostgreSQL combinadas com o catálogo atualizado."""
    with engine.connect() as conn:
        df_serv = pd.read_sql(
            text("SELECT linha_credito, tipo_servico, descricao_servico FROM aux_servicos ORDER BY tipo_servico"),
            conn,
        )
        df_listas = pd.read_sql(
            text("SELECT categoria, valor FROM aux_listas_gerais ORDER BY categoria, valor"),
            conn,
        )
        df_cont = pd.read_sql(
            text("SELECT id, nome, COALESCE(cnpj, '') AS cnpj FROM contabilidades ORDER BY nome"),
            conn,
        )

    listas_db = {}
    for cat, grupo in df_listas.groupby("categoria"):
        listas_db[cat] = [normalizar_espacos(v) for v in grupo["valor"].tolist() if str(v).strip()]

    catalogo_completo = {k: dict(v) for k, v in CATALOGO_SERVICOS.items()}
    for _, r in df_serv.iterrows():
        s = normalizar_espacos(r["tipo_servico"])
        if s and s not in catalogo_completo:
            catalogo_completo[s] = {
                "linha": normalizar_grupo_linha_credito(r["linha_credito"], s),
                "descricao": str(r["descricao_servico"] or ""),
                "itens": listas_db.get("ITEM", []),
            }

    def _unir(padrao, extras, manter_no_fim=()):
        combinados = [normalizar_espacos(x) for x in (list(padrao) + list(extras)) if str(x or "").strip()]
        return ordenar_alfabetico_ptbr(combinados, manter_no_fim=manter_no_fim)

    # Aplica customizações salvas pelo ADMIN MASTER na tabela configuracoes_sistema
    cfg_din = carregar_configuracoes_sistema()
    servs_custom = cfg_din.get("servicos_custom") or {}
    for nome_s, dados_s in servs_custom.items():
        if isinstance(dados_s, dict):
            if dados_s.get("_removido"):
                catalogo_completo.pop(nome_s, None)
            else:
                catalogo_completo[nome_s] = {
                    "linha": normalizar_grupo_linha_credito(dados_s.get("linha"), nome_s),
                    "descricao": str(dados_s.get("descricao") or ""),
                    "itens": ordenar_alfabetico_ptbr(dados_s.get("itens") or []),
                }

    adicoes = (cfg_din.get("listas_custom") or {}).get("adicoes") or {}
    remocoes = (cfg_din.get("listas_custom") or {}).get("remocoes") or {}

    def _aplicar_cat(cat_nome, padrao, manter_no_fim=()):
        rem_set = {normalizar_espacos(x).upper() for x in remocoes.get(cat_nome, [])}
        combinados = _unir(padrao, list(listas_db.get(cat_nome, [])) + list(adicoes.get(cat_nome, [])), manter_no_fim=manter_no_fim)
        return [x for x in combinados if x.upper() not in rem_set]

    listas_finais = {
        "CARENCIA": _aplicar_cat("CARENCIA", CARENCIAS_PADRAO),
        "CULTURA": _aplicar_cat("CULTURA", CULTURAS_MG, manter_no_fim=("OUTRA CULTURA / ATIVIDADE",)),
        "BANCO": _aplicar_cat("BANCO", BANCOS_PADRAO),
        "TIPO_CLIENTE": _aplicar_cat("TIPO_CLIENTE", TIPOS_CLIENTE_PADRAO),
        "TIPO_CREDITO": _aplicar_cat("TIPO_CREDITO", TIPOS_CREDITO_PESSOAL_PADRAO),
        "TIPO_ENVIO": _aplicar_cat("TIPO_ENVIO", TIPOS_ENVIO_PADRAO),
        "GARANTIA_REAL": _aplicar_cat("GARANTIA_REAL", TIPOS_GARANTIA_REAL_PADRAO),
        "TODOS_ITENS": _unir(
            [it for v in catalogo_completo.values() for it in v.get("itens", [])],
            listas_db.get("ITEM", []),
        ),
    }
    return catalogo_completo, listas_finais, df_cont


def _lavoura_cafe_vazia():
    """Retorna uma linha/lote vazio de lavoura de café dentro da propriedade."""
    return {
        "variedades": "",
        "idade": "",
        "espacamento": "",
        "num_pes": None,
    }


def _normalizar_lavouras_propriedade(prop_dict, min_linhas=2):
    """
    Garante que `prop_dict['lavouras_cafe']` exista como lista de dicionários
    (retrocompatível com propostas antigas que tinham apenas os campos únicos)
    e tenha pelo menos `min_linhas` linhas prontas para preenchimento na tela.
    """
    raw_lavs = prop_dict.get("lavouras_cafe")
    lavs = []
    if isinstance(raw_lavs, list) and len(raw_lavs) > 0:
        for lv in raw_lavs:
            if not isinstance(lv, dict):
                continue
            lavs.append({
                "variedades": str(lv.get("variedades") or ""),
                "idade": str(lv.get("idade") or ""),
                "espacamento": str(lv.get("espacamento") or ""),
                "num_pes": num_int_ou_none(lv.get("num_pes")),
            })
    else:
        lavs.append({
            "variedades": str(prop_dict.get("variedades") or ""),
            "idade": str(prop_dict.get("idade") or ""),
            "espacamento": str(prop_dict.get("espacamento") or ""),
            "num_pes": num_int_ou_none(prop_dict.get("num_pes")),
        })

    while len(lavs) < min_linhas:
        lavs.append(_lavoura_cafe_vazia())

    prop_dict["lavouras_cafe"] = lavs
    return lavs


def _consolidar_lavouras_propriedade(prop_dict):
    """
    Sincroniza a lista `lavouras_cafe` com os campos resumidos/compatíveis da propriedade
    (`num_pes_total`, `variedades`, `idade`, `espacamento`, `num_pes`).
    """
    lavs = _normalizar_lavouras_propriedade(prop_dict, min_linhas=1)
    soma_pes = 0
    tem_pes = False
    vars_l, idades_l, esps_l = [], [], []
    for lv in lavs:
        np_v = num_int_ou_none(lv.get("num_pes"))
        lv["num_pes"] = np_v
        if np_v is not None and np_v > 0:
            soma_pes += np_v
            tem_pes = True
        v_s = str(lv.get("variedades") or "").strip()
        i_s = formatar_idade_anos(lv.get("idade"))
        lv["idade"] = i_s
        e_s = str(lv.get("espacamento") or "").strip()
        if v_s and v_s not in vars_l:
            vars_l.append(v_s)
        if i_s and i_s not in idades_l:
            idades_l.append(i_s)
        if e_s and e_s not in esps_l:
            esps_l.append(e_s)

    prop_dict["num_pes_total"] = soma_pes if tem_pes else None
    prop_dict["num_pes"] = soma_pes if tem_pes else None
    prop_dict["variedades"] = " / ".join(vars_l)
    prop_dict["idade"] = " / ".join(idades_l)
    prop_dict["espacamento"] = " / ".join(esps_l)
    return prop_dict


def _propriedade_vazia():
    """Na Análise Produtiva, todos os campos monetários iniciam vazios (None) — sem 0,00."""
    p = {
        "nome": "", "matricula": "", "num_pes": None, "num_pes_total": None,
        "espacamento": "", "variedades": "", "idade": "",
        "lavouras_cafe": [_lavoura_cafe_vazia(), _lavoura_cafe_vazia()],
        "prev_2027": "",
        "prod_2026": "", "prod_2025": "", "prod_2024": "",
        "venda_2026": None, "venda_2025": None, "venda_2024": None,
    }
    return p


# Lista de campos escalares que têm widgets na tela (separados por prefixo _w_ para
# nunca perder dados ao trocar entre abas no Streamlit!)
CAMPOS_ESCALARES = [
    "sede_regularize",
    "local_emissao", "data_proposta", "parceiro", "banco_destino", "banco_destino_custom",
    "banco_municipio", "banco_municipio_custom",
    "cliente_cpf", "cliente_nome", "cliente_telefone", "tipo_cliente",
    "cep", "rua", "localidade", "bairro", "cidade", "uf",
    "contabilidade_nome", "imovel_beneficiado_texto",
    "filtro_linha_credito", "tipo_servico", "descricao_servico",
    "item_financiado", "item_financiado_custom", "cultura", "carencia",
    "valor_proposto", "tipo_envio_docs", "data_envio_docs",
    "garantia_real_tipo", "garantia_real_imovel", "garantia_real_matricula",
    "faixa_honorario_idx", "desconto_extra", "acrescimos", "descricao_acrescimos", "forma_pagamento",
    "avalista_nome", "avalista_cpf", "conjuge_avalista_nome", "conjuge_avalista_cpf",
    "credito_modalidades", "credito_valor", "parcela_consorcio", "num_parcelas_consorcio",
    "parecer_agencia", "observacoes_internas", "senha_gov_br",
    "numero_car", "geo_finalidade", "geo_responsavel_tecnico", "geo_municipio", "geo_observacao_tecnica",
    "renda_extra_1_desc", "renda_extra_1_val",
    "renda_extra_2_desc", "renda_extra_2_val", "bens", "observacoes_internas_producao",
]

# Campos monetários no padrão brasileiro com R$ (ex.: R$ 10.000,00; quando vazio fica em branco)
# Campos de texto livre que recebem correção ortográfica completa + 1ª palavra maiúscula
CAMPOS_TEXTO_LIVRE_CORRECAO = {
    "local_emissao", "parceiro", "banco_destino_custom", "banco_municipio_custom",
    "rua", "localidade", "bairro", "cidade", "imovel_beneficiado_texto",
    "descricao_servico", "item_financiado_custom", "garantia_real_imovel",
    "descricao_acrescimos", "parecer_agencia", "observacoes_internas",
    "geo_finalidade", "geo_municipio", "geo_observacao_tecnica",
    "renda_extra_1_desc", "renda_extra_2_desc", "bens", "observacoes_internas_producao",
}

# Campos de nomes de pessoas: corrigem acentos clássicos e 1ª letra maiúscula (sem alterar sobrenomes raros)
CAMPOS_NOME_PESSOA_CORRECAO = {
    "cliente_nome", "avalista_nome", "conjuge_avalista_nome", "geo_responsavel_tecnico",
}

CAMPOS_MONETARIOS_ESCALARES = {
    "valor_proposto",
    "credito_valor",
    "beneficio_valor",
    "parcela_consorcio",
    "renda_extra_1_val",
    "renda_extra_2_val",
    "desconto_extra",
    "acrescimos",
}


def inicializar_estado_proposta():
    """Inicializa os campos isolados na sessão do usuário atual."""
    padrao = {
        "proposta_id_edicao": None,
        "proposta_criado_por": None,
        "proposta_atualizado_em": "",
        "proposta_atualizado_por": "",
        "proposta_ultima_impressao_envio": "",
        "desconto_liberado_por_admin": False,
        "auto_save_ativo": bool(SISTEMA_ATUAL.get("auto_save_padrao", True)),
        "_ultimo_hash_salvo": None,
        "_ultimo_autosave_txt": "",
        "_toast_autosave": "",
        "_autosave_pendente": False,
        "sede_regularize": unidade_usuario_logado(),
        "local_emissao": (SEDES_REGULARIZE.get(unidade_usuario_logado()) or {}).get("cidade_padrao") or EMPRESA_ATUAL["cidade_padrao"],
        "data_proposta": hoje_brasilia(),
        "parceiro": EMPRESA_ATUAL["nome_fantasia"],
        "banco_destino": "",
        "banco_destino_custom": "",
        "banco_municipio": "",
        "banco_municipio_custom": "",
        "bancos_adicionais": [],
        "cliente_cpf": "",
        "cliente_nome": "",
        "cliente_telefone": "",
        "tipo_cliente": "",
        "cep": "",
        "rua": "",
        "localidade": "",
        "bairro": "",
        "cidade": "",
        "uf": EMPRESA_ATUAL["uf_padrao"],
        "aviso_cep": "",
        "contabilidade_nome": "",
        "contabilidade_cnpj": "",
        "imovel_beneficiado_texto": "",
        "filtro_linha_credito": "TODAS AS LINHAS",
        "tipo_servico": "",
        "descricao_servico": "",
        "item_financiado": "",
        "item_financiado_custom": "",
        "cultura": "",
        "carencia": "",
        "valor_proposto": None,
        "tipo_envio_docs": "",
        "data_envio_docs": "",
        "faixa_honorario_idx": 2,
        "desconto_extra": None,
        "acrescimos": None,
        "forma_pagamento": "Na emissão da minuta",
        "num_parcelas": None,
        "avalista_nome": "",
        "avalista_cpf": "",
        "conjuge_avalista_nome": "",
        "conjuge_avalista_cpf": "",
        "credito_tipo": "",
        "credito_modalidades": [],
        "credito_valor": None,
        "beneficio_valor": None,
        "parcela_consorcio": None,
        "num_parcelas_consorcio": None,
        "garantia_real_tipo": "",
        "garantia_real_imovel": "",
        "garantia_real_matricula": "",
        "descricao_acrescimos": "",
        "parecer_agencia": "",
        "observacoes_internas": "",
        "senha_gov_br": "",
        "status_proposta": "EM ANDAMENTO",
        "data_baixa": None,
        "historico_pagamento": [],
        "recibo_anexado": {},
        "glebas_kml": [],
        "camadas_car": [],
        "geo_anexo": {},
        "numero_car": "",
        "car_consulta_dados": {},
        "analise_enquadramento": {},
        "geo_finalidade": "",
        "geo_responsavel_tecnico": "",
        "geo_municipio": "",
        "geo_observacao_tecnica": "",
        "checklist_docs": {},
        "propriedades_lista": [_propriedade_vazia()],
        "semoventes": {
            "vacas_leite": None, "litros_dia": None, "preco_litro": None,
            "boi_corte": None, "novilhas": None, "bezerros": None,
        },
        "renda_extra_1_desc": "",
        "renda_extra_1_val": None,
        "renda_extra_2_desc": "",
        "renda_extra_2_val": None,
        "bens": "",
        "observacoes_internas_producao": "",
    }
    for k, v in padrao.items():
        if k not in st.session_state:
            st.session_state[k] = v


# ============================================================================
# 5. SINCRONIZAÇÃO DE WIDGETS E SALVAMENTO AUTOMÁTICO AO TROCAR DE ABA
# ============================================================================
def limpar_chaves_widgets():
    """Remove chaves temporárias _w_* para os campos recarregarem do estado principal."""
    for k in list(st.session_state.keys()):
        if k.startswith("_w_"):
            del st.session_state[k]


def definir_campo(chave, valor, atualizar_widget=True):
    """Atualiza o dado principal e, quando permitido, o widget correspondente."""
    if chave in CAMPOS_MONETARIOS_ESCALARES:
        num = parse_moeda_br(valor)
        st.session_state[chave] = num
        val_widget = fmt_input_moeda_br(num)
    else:
        st.session_state[chave] = valor
        val_widget = valor

    if atualizar_widget:
        wk = f"_w_{chave}"
        if wk in st.session_state:
            try:
                st.session_state[wk] = val_widget
            except Exception:
                # Se o widget já foi desenhado nesta execução, mantém o estado principal atualizado sem erro
                pass


def preparar_widget(chave):
    """Garante que o widget _w_<chave> comece com o valor atual sem disparar avisos."""
    wk = f"_w_{chave}"
    if wk not in st.session_state:
        st.session_state[wk] = st.session_state.get(chave)
    return wk


def preparar_widget_moeda(chave):
    """Garante que um campo monetário comece formatado como 'R$ 10.000,00' ou '' (nunca 'R$ 0,00')."""
    wk = f"_w_{chave}"
    if wk not in st.session_state:
        st.session_state[wk] = fmt_input_moeda_br(st.session_state.get(chave))
    return wk


def preparar_widget_lista(chave, opcoes):
    """Garante que um selectbox tenha valor válido dentro de opcoes sem avisos."""
    wk = f"_w_{chave}"
    atual = st.session_state.get(chave)
    if atual not in opcoes:
        atual = opcoes[0] if opcoes else ""
        st.session_state[chave] = atual
    if wk not in st.session_state or st.session_state[wk] not in opcoes:
        st.session_state[wk] = atual
    return wk


def _tentar_carregar_existente_por_cpf(dig_cpf):
    """
    Quando o usuário digita um CPF/CNPJ válido (11 ou 14 dígitos) em uma ficha em branco,
    verifica se o cliente já possui proposta ou cadastro no banco e carrega automaticamente
    para que qualquer edição atualize e substitua os dados sem duplicar!
    """
    if st.session_state.get("proposta_id_edicao"):
        return False
    # Só auto-carrega se o formulário da proposta ainda estiver limpo (evita sobrescrever digitação nova)
    if (
        st.session_state.get("valor_proposto")
        or st.session_state.get("tipo_servico")
        or st.session_state.get("imovel_beneficiado_texto")
    ):
        return False
    try:
        ver_todas = pode_acessar_todas_unidades()
        sede_u = unidade_usuario_logado()
        with engine.connect() as conn:
            row_p = conn.execute(
                text("""
                    SELECT id
                    FROM propostas
                    WHERE cliente_cpf_cnpj = :cpf
                      AND (:ver_todas = TRUE OR COALESCE(NULLIF(sede_regularize, ''), 'MATRIZ — DIVINO (MG)') = :sede_u)
                    ORDER BY id DESC
                    LIMIT 1
                """),
                {"cpf": dig_cpf, "ver_todas": ver_todas, "sede_u": sede_u},
            ).first()
            if row_p:
                cb_carregar_proposta(row_p[0])
                st.session_state["_toast_autosave"] = f"📂 Proposta #{row_p[0]} carregada automaticamente para atualização."
                return True
            row_c = conn.execute(
                text("""
                    SELECT 1
                    FROM clientes c
                    WHERE c.cpf_cnpj = :cpf
                      AND (
                          :ver_todas = TRUE
                          OR COALESCE(NULLIF(c.sede_unidade, ''), 'MATRIZ — DIVINO (MG)') = :sede_u
                          OR EXISTS (
                              SELECT 1 FROM propostas p
                              WHERE p.cliente_cpf_cnpj = c.cpf_cnpj
                                AND COALESCE(NULLIF(p.sede_regularize, ''), 'MATRIZ — DIVINO (MG)') = :sede_u
                          )
                      )
                """),
                {"cpf": dig_cpf, "ver_todas": ver_todas, "sede_u": sede_u},
            ).first()
            if row_c:
                cb_carregar_cliente(dig_cpf, carregar_ultima_proposta=False)
                st.session_state["_toast_autosave"] = "📂 Cadastro do cliente carregado automaticamente."
                return True
    except Exception:
        pass
    return False


def cb_sync_campo(chave, formatar_doc=False, formatar_moeda=False, formatar_tel=False, somente_cpf=False):
    """Copia, valida e formata o valor digitado no widget _w_<chave> e aciona salvamento automático."""
    wk = f"_w_{chave}"
    carregou_existente = False
    if wk in st.session_state:
        val = st.session_state[wk]
        if formatar_doc:
            ok_doc, _, dig_doc = validar_cpf_cnpj(val, permitir_vazio=True, somente_cpf=somente_cpf)
            if ok_doc and dig_doc:
                fmt_v = fmt_doc(dig_doc)
                st.session_state[wk] = fmt_v
                st.session_state[chave] = fmt_v
                if chave == "cliente_cpf":
                    carregou_existente = _tentar_carregar_existente_por_cpf(dig_doc)
            elif not dig_doc:
                st.session_state[wk] = ""
                st.session_state[chave] = ""
            else:
                # Mantém os dígitos digitados para o usuário corrigir; validação bloqueia o salvamento
                st.session_state[wk] = dig_doc
                st.session_state[chave] = dig_doc
        elif formatar_tel:
            ok_tel, _, dig_tel = validar_telefone_br(val, permitir_vazio=True)
            if ok_tel and dig_tel:
                fmt_t = fmt_telefone(dig_tel)
                st.session_state[wk] = fmt_t
                st.session_state[chave] = fmt_t
            elif not dig_tel:
                st.session_state[wk] = ""
                st.session_state[chave] = ""
            else:
                # Mantém os dígitos digitados para o usuário corrigir; validação bloqueia o salvamento
                st.session_state[wk] = dig_tel
                st.session_state[chave] = dig_tel
        elif formatar_moeda or chave in CAMPOS_MONETARIOS_ESCALARES:
            num = parse_moeda_br(val)
            st.session_state[chave] = num
            st.session_state[wk] = fmt_input_moeda_br(num)
        elif isinstance(val, str) and chave in CAMPOS_TEXTO_LIVRE_CORRECAO:
            val_corr = corrigir_ortografia_e_capitalizar(val, permitir_fuzzy=True, capitalizar_frases=True)
            st.session_state[wk] = val_corr
            st.session_state[chave] = val_corr
        elif isinstance(val, str) and chave in CAMPOS_NOME_PESSOA_CORRECAO:
            val_corr = corrigir_ortografia_e_capitalizar(val, permitir_fuzzy=False, capitalizar_frases=False)
            st.session_state[wk] = val_corr
            st.session_state[chave] = val_corr
        else:
            st.session_state[chave] = val

    if not carregou_existente:
        executar_salvamento_automatico(origem="edicao")


def cb_sync_prop_texto(idx, pref, campo_p, modo="texto"):
    """
    Corrige ortografia/acentos, capitaliza a 1ª palavra e aplica unidade automática:
    - modo='sacas': acrescenta 'sacas' nos campos de colheita / previsão de safra.
    - modo='texto': correção ortográfica + 1ª palavra maiúscula (ex.: Nome da Propriedade).
    - modo='cru': apenas sincroniza sem alterar (ex.: Matrícula).
    """
    wk = f"_w_p_{pref}_{idx}"
    if wk in st.session_state:
        val_raw = str(st.session_state[wk] or "")
        if modo == "sacas":
            val_fmt = formatar_colheita_sacas(
                corrigir_ortografia_e_capitalizar(val_raw, permitir_fuzzy=True, capitalizar_frases=False)
            )
        elif modo == "texto":
            val_fmt = corrigir_ortografia_e_capitalizar(val_raw, permitir_fuzzy=True, capitalizar_frases=False)
        else:
            val_fmt = val_raw.strip()
        st.session_state[wk] = val_fmt
        props = st.session_state.get("propriedades_lista", [])
        if 0 <= idx < len(props):
            props[idx][campo_p] = val_fmt
    executar_salvamento_automatico(origem="edicao")


def cb_sync_lavoura_texto(idx, l_idx, pref_l, campo_l, modo="texto"):
    """
    Formata campos de cada lote de lavoura de café na Aba 2:
    - modo='idade': acrescenta automaticamente 'anos' (ex.: '8' -> '8 anos').
    - modo='texto': correção ortográfica + 1ª palavra maiúscula (ex.: 'catuai vermelho' -> 'Catuaí vermelho').
    - modo='cru': sincroniza espaçamento/números sem alterar texto.
    """
    wk = f"_w_p_lav_{pref_l}_{idx}_{l_idx}"
    if wk in st.session_state:
        val_raw = st.session_state[wk]
        if modo == "idade":
            val_fmt = formatar_idade_anos(
                corrigir_ortografia_e_capitalizar(str(val_raw or ""), permitir_fuzzy=True, capitalizar_frases=False)
            )
            st.session_state[wk] = val_fmt
        elif modo == "texto":
            val_fmt = corrigir_ortografia_e_capitalizar(str(val_raw or ""), permitir_fuzzy=True, capitalizar_frases=False)
            st.session_state[wk] = val_fmt
        elif modo == "int":
            val_fmt = num_int_ou_none(val_raw)
        else:
            val_fmt = str(val_raw or "").strip()
            st.session_state[wk] = val_fmt
        props = st.session_state.get("propriedades_lista", [])
        if 0 <= idx < len(props):
            lavs = _normalizar_lavouras_propriedade(props[idx], min_linhas=1)
            if 0 <= l_idx < len(lavs):
                lavs[l_idx][campo_l] = val_fmt
                _consolidar_lavouras_propriedade(props[idx])
    executar_salvamento_automatico(origem="edicao")


def cb_sync_prop_moeda(idx, pref, campo_p):
    """Formata valores monetários de venda nas propriedades (ex.: R$ 10.000,00; vazio -> '') e auto-salva."""
    wk = f"_w_p_{pref}_{idx}"
    if wk in st.session_state:
        num = parse_moeda_br(st.session_state[wk])
        st.session_state[wk] = fmt_input_moeda_br(num)
        props = st.session_state.get("propriedades_lista", [])
        if 0 <= idx < len(props):
            props[idx][campo_p] = num
    executar_salvamento_automatico(origem="edicao")


def cb_sync_sem_moeda(campo_s):
    """Formata valores monetários de semoventes (ex.: R$ 2,45 ou R$ 10.000,00; vazio -> '') e auto-salva."""
    wk = f"_w_sem_{campo_s}"
    if wk in st.session_state:
        num = parse_moeda_br(st.session_state[wk])
        st.session_state[wk] = fmt_input_moeda_br(num)
        st.session_state.setdefault("semoventes", {})[campo_s] = num
    executar_salvamento_automatico(origem="edicao")


def sincronizar_widgets_para_estado():
    """
    Lê os valores atuais dos widgets (_w_*) para o estado principal ANTES de
    salvar, gerar PDF ou trocar de aba.
    IMPORTANTE: Nunca escreve de volta em st.session_state[wk] aqui, para evitar
    StreamlitWidgetAlreadyInstantiatedError quando chamada no meio da página!
    A formatação visual de volta no campo acontece apenas nos callbacks on_change.
    """
    # 1. Campos escalares
    for campo in CAMPOS_ESCALARES:
        wk = f"_w_{campo}"
        if wk in st.session_state:
            val = st.session_state[wk]
            if campo in ("cliente_cpf", "avalista_cpf"):
                dig = apenas_digitos(val)
                st.session_state[campo] = fmt_doc(dig) if len(dig) in (11, 14) else dig
            elif campo == "conjuge_avalista_cpf":
                dig = apenas_digitos(val)
                st.session_state[campo] = fmt_doc(dig) if len(dig) == 11 else dig
            elif campo == "cliente_telefone":
                dig = apenas_digitos(val)
                st.session_state[campo] = fmt_telefone(dig) if len(dig) == 11 else dig
            elif campo in CAMPOS_MONETARIOS_ESCALARES:
                st.session_state[campo] = parse_moeda_br(val)
            else:
                st.session_state[campo] = val

    # 2. Checklist de Documentos
    chk = st.session_state.get("checklist_docs", {})
    for k in list(st.session_state.keys()):
        if k.startswith("_w_chk_"):
            chave_doc = k[len("_w_chk_"):]
            chk[chave_doc] = bool(st.session_state[k])
    st.session_state["checklist_docs"] = chk

    # 3. Propriedades da Análise Produtiva (incluindo múltiplas lavouras/variedades por propriedade)
    props = st.session_state.get("propriedades_lista", [])
    mapa_prop_campos = {
        "nome": "nome", "mat": "matricula", "pr27": "prev_2027",
        "p26": "prod_2026", "p25": "prod_2025", "p24": "prod_2024",
        "v26": "venda_2026", "v25": "venda_2025", "v24": "venda_2024",
    }
    for idx, p in enumerate(props):
        for pref, campo_p in mapa_prop_campos.items():
            wk = f"_w_p_{pref}_{idx}"
            if wk in st.session_state:
                if pref in ("v26", "v25", "v24"):
                    p[campo_p] = parse_moeda_br(st.session_state[wk])
                elif pref in ("pr27", "p26", "p25", "p24"):
                    p[campo_p] = formatar_colheita_sacas(
                        corrigir_ortografia_e_capitalizar(str(st.session_state[wk] or ""), permitir_fuzzy=True, capitalizar_frases=False)
                    )
                elif pref == "nome":
                    p[campo_p] = corrigir_ortografia_e_capitalizar(str(st.session_state[wk] or ""), permitir_fuzzy=True, capitalizar_frases=False)
                else:
                    p[campo_p] = st.session_state[wk]

        lavs = _normalizar_lavouras_propriedade(p, min_linhas=1)
        for l_idx, lv in enumerate(lavs):
            for pref_l, campo_l in [("var", "variedades"), ("id", "idade"), ("esp", "espacamento"), ("pes", "num_pes")]:
                wk_l = f"_w_p_lav_{pref_l}_{idx}_{l_idx}"
                if wk_l in st.session_state:
                    if pref_l == "pes":
                        lv[campo_l] = num_int_ou_none(st.session_state[wk_l])
                    elif pref_l == "id":
                        lv[campo_l] = formatar_idade_anos(
                            corrigir_ortografia_e_capitalizar(str(st.session_state[wk_l] or ""), permitir_fuzzy=True, capitalizar_frases=False)
                        )
                    elif pref_l == "var":
                        lv[campo_l] = corrigir_ortografia_e_capitalizar(str(st.session_state[wk_l] or ""), permitir_fuzzy=True, capitalizar_frases=False)
                    else:
                        lv[campo_l] = st.session_state[wk_l]
        _consolidar_lavouras_propriedade(p)

    # 4. Semoventes da Análise Produtiva
    sem = st.session_state.get("semoventes", {})
    for campo_s in ("vacas_leite", "litros_dia", "preco_litro", "boi_corte", "novilhas", "bezerros"):
        wk = f"_w_sem_{campo_s}"
        if wk in st.session_state:
            if campo_s == "preco_litro":
                sem[campo_s] = parse_moeda_br(st.session_state[wk])
            else:
                sem[campo_s] = st.session_state[wk]
    st.session_state["semoventes"] = sem


def _calcular_hash_proposta(d):
    """Cria uma assinatura única dos dados atuais para só auto-salvar quando houver alteração real."""
    payload = json.dumps(d, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def cb_buscar_cep():
    """Consulta o CEP antes de redesenhar a tela e preenche Rua, Bairro, Cidade e UF."""
    sincronizar_widgets_para_estado()
    cep_digitado = st.session_state.get("cep", "")
    dig = apenas_digitos(cep_digitado)
    if len(dig) != 8:
        st.session_state["aviso_cep"] = "erro:Digite um CEP válido com 8 números."
        return

    definir_campo("cep", fmt_cep(dig))
    res = buscar_cep_online(dig)
    if not res:
        st.session_state["aviso_cep"] = "erro:CEP não encontrado nos Correios. Confira os números ou preencha o endereço manualmente."
        return

    definir_campo("cidade", res["cidade"] or st.session_state.get("cidade", ""))
    definir_campo("uf", res["uf"] or st.session_state.get("uf", "MG"))
    definir_campo("bairro", res["bairro"])
    definir_campo("rua", res["rua"])

    if res["rua"]:
        st.session_state["aviso_cep"] = f"ok:Endereço encontrado: {res['rua']} — {res['bairro']} ({res['cidade']}/{res['uf']})."
    else:
        st.session_state["aviso_cep"] = (
            f"info:CEP geral do município ({res['cidade']}/{res['uf']}). Os Correios não vinculam nome de rua a CEPs únicos de cidade — digite a rua ou localidade manualmente."
        )
    executar_salvamento_automatico(origem="edicao")


def cb_ir_subaba_a1(subaba_cod):
    """Alterna entre 'dados' e 'docs' na Aba 1 e mantém a escolha mesmo após salvar ou rodar IA."""
    st.session_state["_subaba_a1"] = subaba_cod


def cb_limpar_formulario():
    chaves_manter = {
        "usuario_logado", "usuario_nome", "usuario_perfil", "usuario_sede",
        "usuario_permissoes", "_usuarios_sincronizados", "auto_save_ativo", "admin_painel_liberado", "admin_master_config_liberado",
    }
    for k in list(st.session_state.keys()):
        if k not in chaves_manter:
            del st.session_state[k]
    inicializar_estado_proposta()
    st.session_state["_nav_aba"] = "📋 1. Nova Proposta & Cliente"
    st.session_state["_subaba_a1"] = "dados"
    _solicitar_rolagem_topo()


def cb_ao_trocar_servico(catalogo):
    """Atualiza automaticamente a Descrição do Serviço e limpa/ajusta o item daquela linha."""
    cb_sync_campo("tipo_servico")
    serv = st.session_state.get("tipo_servico", "")
    info = catalogo.get(serv)
    if info:
        definir_campo("descricao_servico", info.get("descricao", ""))
        itens_linha = info.get("itens", [])
        if st.session_state.get("item_financiado") not in itens_linha:
            definir_campo("item_financiado", "")
    else:
        definir_campo("descricao_servico", "")
        definir_campo("item_financiado", "")
    executar_salvamento_automatico(origem="edicao")


def cb_aplicar_imovel_salvo():
    esc = st.session_state.get("_w_seletor_imovel_salvo", "")
    if esc:
        definir_campo("imovel_beneficiado_texto", esc)
        executar_salvamento_automatico(origem="edicao")


def cb_aplicar_imovel_garantia():
    esc = st.session_state.get("_w_seletor_imovel_garantia", "")
    if not esc:
        return
    if " | Mat. " in esc:
        nome_g, mat_g = esc.split(" | Mat. ", 1)
    else:
        nome_g, mat_g = esc, ""
    definir_campo("garantia_real_imovel", nome_g.strip())
    if mat_g.strip():
        definir_campo("garantia_real_matricula", mat_g.strip())
    executar_salvamento_automatico(origem="edicao")


def obter_municipios_e_instituicoes_da_sede(sede_chave, municipio_selecionado, listas_cat_atual):
    """
    Retorna (eh_matriz, raio_km, lista_municipios_sede, lista_instituicoes_para_cidade, mapa_sede).
    - Para MATRIZ — DIVINO (MG): mantém 100% intactos os dados originais da Matriz!
    - Para POÇOS DE CALDAS (MG) e VARGINHA (MG): lista os municípios no raio de 100 km
      e, ao selecionar a cidade, muda automaticamente para as instituições financeiras presentes nela.
    """
    info_sede = SEDES_REGULARIZE.get(sede_chave) or SEDES_REGULARIZE["MATRIZ — DIVINO (MG)"]
    if info_sede.get("modo_matriz", True):
        return (
            True,
            int(info_sede.get("raio_km", 150)),
            list(MUNICIPIOS_BANCOS_150KM_DIVINO),
            list(listas_cat_atual.get("BANCO", BANCOS_PADRAO)),
            {},
        )

    mapa_sede = INSTITUICOES_POR_SEDE.get(sede_chave, {})
    muns_sede = ordenar_alfabetico_ptbr(list(mapa_sede.keys()))
    mun_limpo = str(municipio_selecionado or "").strip()

    if mun_limpo and mun_limpo in mapa_sede:
        insts_cidade = ordenar_alfabetico_ptbr(list(mapa_sede[mun_limpo]))
    else:
        # Enquanto nenhuma cidade específica for escolhida (ou em 'OUTRO MUNICÍPIO'),
        # exibe todas as instituições distintas presentes na região da Sede + bancos padrão
        todas_regiao = set(listas_cat_atual.get("BANCO", BANCOS_PADRAO))
        for lst_i in mapa_sede.values():
            todas_regiao.update(lst_i)
        insts_cidade = ordenar_alfabetico_ptbr(list(todas_regiao))

    return False, int(info_sede.get("raio_km", 100)), muns_sede, insts_cidade, mapa_sede


def cb_ao_trocar_sede():
    """Ao trocar a Sede (Matriz Divino / Poços de Caldas / Varginha), ajusta Local de Emissão, Municípios e Bancos."""
    cb_sync_campo("sede_regularize")
    sede_nova = st.session_state.get("sede_regularize") or "MATRIZ — DIVINO (MG)"
    info_sede = SEDES_REGULARIZE.get(sede_nova) or SEDES_REGULARIZE["MATRIZ — DIVINO (MG)"]
    cid_sede = info_sede.get("cidade_padrao") or EMPRESA_ATUAL["cidade_padrao"]

    definir_campo("local_emissao", cid_sede)
    definir_campo("banco_municipio_custom", "")
    definir_campo("banco_destino_custom", "")

    if info_sede.get("modo_matriz", True):
        # Na Matriz, mantém o comportamento original (sem mexer nos dados de Divino)
        if st.session_state.get("banco_municipio") not in MUNICIPIOS_BANCOS_150KM_DIVINO:
            definir_campo("banco_municipio", "")
    else:
        mapa_sede = INSTITUICOES_POR_SEDE.get(sede_nova, {})
        cid_padrao_uf = f"{cid_sede} - {info_sede.get('uf', 'MG')}"
        mun_atual = st.session_state.get("banco_municipio", "")
        if mun_atual not in mapa_sede:
            # Já pré-seleciona a própria cidade da Sede para carregar na hora suas instituições financeiras!
            novo_mun = cid_padrao_uf if cid_padrao_uf in mapa_sede else ""
            definir_campo("banco_municipio", novo_mun)
        mun_ef = st.session_state.get("banco_municipio", "")
        insts_mun = mapa_sede.get(mun_ef, [])
        if insts_mun and st.session_state.get("banco_destino") not in insts_mun:
            definir_campo("banco_destino", "")
    executar_salvamento_automatico(origem="edicao")


def cb_ao_trocar_municipio_banco():
    """Quando o usuário seleciona uma cidade em Poços de Caldas ou Varginha, atualiza as instituições referentes àquela cidade."""
    cb_sync_campo("banco_municipio")
    sede_atual = st.session_state.get("sede_regularize") or "MATRIZ — DIVINO (MG)"
    info_sede = SEDES_REGULARIZE.get(sede_atual) or SEDES_REGULARIZE["MATRIZ — DIVINO (MG)"]
    if not info_sede.get("modo_matriz", True):
        mapa_sede = INSTITUICOES_POR_SEDE.get(sede_atual, {})
        mun_esc = st.session_state.get("banco_municipio", "")
        if mun_esc in mapa_sede:
            insts_cid = mapa_sede[mun_esc]
            definir_campo("banco_destino_custom", "")
            if st.session_state.get("banco_destino") not in insts_cid:
                # Se a cidade tiver apenas 1 instituição, já seleciona automaticamente; senão limpa para o usuário escolher
                definir_campo("banco_destino", insts_cid[0] if len(insts_cid) == 1 else "")
    executar_salvamento_automatico(origem="edicao")


def sincronizar_anexo_geo():
    """
    Cria ou atualiza automaticamente o dossiê/arquivo georreferenciado anexado à proposta
    (metadados técnicos + camadas de referência CAR + arquivo .KML embutido).
    """
    glebas = list(st.session_state.get("glebas_kml") or [])
    camadas_car = list(st.session_state.get("camadas_car") or [])
    if not glebas and not camadas_car:
        st.session_state["geo_anexo"] = {}
        return {}

    pid = st.session_state.get("proposta_id_edicao")
    cod_geo = f"GEO-{int(pid):05d}" if pid else "GEO-ANEXO"
    nome_cli = st.session_state.get("cliente_nome") or "PROPOSTA"
    slug_cli = re.sub(r"[^A-Za-z0-9_-]+", "_", nome_cli).strip("_") or "GLEBAS"
    area_tot = round(sum(float(g.get("area_ha") or 0.0) for g in glebas), 4)
    perim_tot = round(sum(float(g.get("perimetro_m") or 0.0) for g in glebas), 2)

    mun_default = f"{st.session_state.get('cidade') or ''} - {st.session_state.get('uf') or ''}".strip(" -")
    mun_gleba = (st.session_state.get("geo_municipio") or "").strip() or mun_default
    item_sel = st.session_state.get("item_financiado") or ""
    if item_sel == "OUTRO ITEM (DIGITAR MANUALMENTE)":
        item_sel = st.session_state.get("item_financiado_custom") or ""
    finalidade = (st.session_state.get("geo_finalidade") or "").strip() or item_sel or "Demarcação de Gleba Rural"

    kml_str = gerar_kml_completo(
        glebas,
        camadas_car=camadas_car,
        titulo_doc=f"{cod_geo} — {nome_cli} ({area_tot:.4f} ha)",
    ).decode("utf-8", errors="replace")

    anexo_dict = {
        "codigo_anexo": cod_geo,
        "proposta_id": pid,
        "nome_arquivo_kml": f"{cod_geo}_{slug_cli}.kml",
        "sistema_referencia": "SIRGAS 2000 (EPSG:4674 / UTM)",
        "numero_car": (st.session_state.get("numero_car") or "").strip(),
        "status_car": str((st.session_state.get("car_consulta_dados") or {}).get("status_car") or "").strip(),
        "car_dados": dict(st.session_state.get("car_consulta_dados") or {}),
        "camadas_car": camadas_car,
        "finalidade": finalidade,
        "responsavel_tecnico": (st.session_state.get("geo_responsavel_tecnico") or "").strip(),
        "municipio_gleba": mun_gleba,
        "observacao_tecnica": (st.session_state.get("geo_observacao_tecnica") or "").strip(),
        "qtd_glebas": len(glebas),
        "area_total_ha": area_tot,
        "perimetro_total_m": perim_tot,
        "anexado": True,
        "atualizado_em": datetime.now(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M"),
        "kml_conteudo": kml_str,
    }
    st.session_state["geo_anexo"] = anexo_dict
    return anexo_dict


def cb_carregar_cliente(cpf_cnpj, carregar_ultima_proposta=True):
    """
    Carrega cliente + propriedades + contabilidade do PostgreSQL.
    Se carregar_ultima_proposta=True e o cliente já tiver proposta salva, carrega
    a proposta mais recente para que qualquer alteração a atualize e substitua automaticamente!
    """
    ver_todas = pode_acessar_todas_unidades()
    sede_u = unidade_usuario_logado()
    if carregar_ultima_proposta:
        try:
            with engine.connect() as conn:
                ult = conn.execute(
                    text("""
                        SELECT id
                        FROM propostas
                        WHERE cliente_cpf_cnpj = :cpf
                          AND (:ver_todas = TRUE OR COALESCE(NULLIF(sede_regularize, ''), 'MATRIZ — DIVINO (MG)') = :sede_u)
                        ORDER BY id DESC
                        LIMIT 1
                    """),
                    {"cpf": apenas_digitos(cpf_cnpj) or cpf_cnpj, "ver_todas": ver_todas, "sede_u": sede_u},
                ).first()
            if ult:
                cb_carregar_proposta(ult[0])
                st.session_state["_toast_autosave"] = f"📂 Cadastro e Proposta #{ult[0]} carregados — alterações serão atualizadas automaticamente."
                return
        except Exception:
            pass

    with engine.connect() as conn:
        cli = conn.execute(
            text("""
                SELECT c.*, ct.nome AS cont_nome, COALESCE(ct.cnpj, '') AS cont_cnpj,
                       COALESCE(NULLIF(c.sede_unidade, ''), 'MATRIZ — DIVINO (MG)') AS cli_sede_unidade
                FROM clientes c
                LEFT JOIN contabilidades ct ON ct.id = c.contabilidade_id
                WHERE c.cpf_cnpj = :cpf
            """),
            {"cpf": cpf_cnpj},
        ).mappings().first()

        if not cli:
            return

        if not ver_todas:
            tem_prop_na_sede = conn.execute(
                text("""
                    SELECT 1 FROM propostas
                    WHERE cliente_cpf_cnpj = :cpf
                      AND COALESCE(NULLIF(sede_regularize, ''), 'MATRIZ — DIVINO (MG)') = :sede_u
                    LIMIT 1
                """),
                {"cpf": cpf_cnpj, "sede_u": sede_u},
            ).first()
            if (not tem_prop_na_sede) and (not usuario_pode_acessar_sede(cli.get("cli_sede_unidade"))):
                st.session_state["_toast_autosave"] = "⛔ Acesso negado: este cliente pertence a outra unidade do escritório."
                return

        props = conn.execute(
            text("""
                SELECT nome_propriedade, COALESCE(matricula, '') AS matricula,
                       num_pes_cafe AS num_pes,
                       COALESCE(espacamento, '') AS espacamento,
                       COALESCE(variedades, '') AS variedades,
                       COALESCE(idade_lavoura, '') AS idade
                FROM propriedades
                WHERE cliente_cpf_cnpj = :cpf
                ORDER BY id
            """),
            {"cpf": cpf_cnpj},
        ).mappings().all()

    limpar_chaves_widgets()
    st.session_state["cliente_cpf"] = fmt_doc(cli["cpf_cnpj"])
    st.session_state["cliente_nome"] = cli["nome"] or ""
    st.session_state["cliente_telefone"] = fmt_telefone(cli["telefone"] or "")
    st.session_state["tipo_cliente"] = cli["tipo_cliente"] or ""
    st.session_state["cep"] = fmt_cep(cli["cep"] or "")
    st.session_state["rua"] = cli["rua"] or ""
    st.session_state["localidade"] = cli["localidade"] or ""
    st.session_state["bairro"] = cli["bairro"] or ""
    st.session_state["cidade"] = cli["cidade"] or ""
    st.session_state["uf"] = cli["uf"] or EMPRESA_ATUAL["uf_padrao"]
    st.session_state["contabilidade_nome"] = cli["cont_nome"] or ""
    st.session_state["contabilidade_cnpj"] = fmt_doc(cli["cont_cnpj"] or "")

    if props:
        lista_p = []
        for p in props:
            item_p = _propriedade_vazia()
            item_p.update({
                "nome": p["nome_propriedade"],
                "matricula": p["matricula"],
                "num_pes": num_int_ou_none(p["num_pes"]),
                "espacamento": p["espacamento"],
                "variedades": p["variedades"],
                "idade": p["idade"],
                "lavouras_cafe": [
                    {
                        "variedades": p["variedades"],
                        "idade": p["idade"],
                        "espacamento": p["espacamento"],
                        "num_pes": num_int_ou_none(p["num_pes"]),
                    },
                    _lavoura_cafe_vazia(),
                ],
            })
            _consolidar_lavouras_propriedade(item_p)
            lista_p.append(item_p)
        st.session_state["propriedades_lista"] = lista_p
        p0 = lista_p[0]
        st.session_state["imovel_beneficiado_texto"] = (
            f"{p0['nome']} Mat {p0['matricula']}".strip() if p0["matricula"] else p0["nome"]
        )
    else:
        st.session_state["propriedades_lista"] = [_propriedade_vazia()]
    st.session_state["aviso_cep"] = ""


def cb_carregar_proposta(proposta_id):
    """Carrega uma proposta salva do histórico para edição ou reimpressão."""
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT p.*,
                       COALESCE(u_upd.nome, '') AS atualizado_por_nome
                FROM propostas p
                LEFT JOIN usuarios_sistema u_upd
                       ON LOWER(u_upd.email) = LOWER(COALESCE(NULLIF(p.atualizado_por, ''), p.criado_por))
                WHERE p.id = :pid
            """),
            {"pid": int(proposta_id)},
        ).mappings().first()

    if not row:
        return

    sede_prop_load = normalizar_sede_unidade(row.get("sede_regularize"))
    if not usuario_pode_acessar_sede(sede_prop_load):
        st.session_state["_toast_autosave"] = f"⛔ Acesso restrito: a Proposta #{proposta_id} pertence à unidade {sede_prop_load}."
        return

    cb_carregar_cliente(row["cliente_cpf_cnpj"], carregar_ultima_proposta=False)
    limpar_chaves_widgets()
    st.session_state["proposta_id_edicao"] = row["id"]
    st.session_state["proposta_criado_por"] = row.get("criado_por") or ""
    dt_ult_raw = row.get("atualizado_em") or row.get("criado_em")
    email_ult_raw = row.get("atualizado_por") or row.get("criado_por") or ""
    st.session_state["proposta_atualizado_em"] = fmt_dt_brasilia(dt_ult_raw)
    st.session_state["proposta_atualizado_por"] = fmt_usuario_historico(email_ult_raw, row.get("atualizado_por_nome") or "")
    st.session_state["desconto_liberado_por_admin"] = False
    st.session_state["data_proposta"] = row["data_proposta"]
    sede_row = row.get("sede_regularize") or "MATRIZ — DIVINO (MG)"
    if sede_row not in SEDES_REGULARIZE:
        sede_row = "MATRIZ — DIVINO (MG)"
    st.session_state["sede_regularize"] = sede_row
    st.session_state["local_emissao"] = row["local_emissao"] or EMPRESA_ATUAL["cidade_padrao"]
    st.session_state["parceiro"] = row["parceiro"] or EMPRESA_ATUAL["nome_fantasia"]
    st.session_state["banco_destino"] = row["banco_destino"] or ""
    st.session_state["banco_destino_custom"] = ""
    st.session_state["banco_municipio"] = row.get("banco_municipio") or ""
    st.session_state["banco_municipio_custom"] = ""
    ba_raw = row.get("bancos_adicionais")
    st.session_state["bancos_adicionais"] = [dict(x) for x in ba_raw if isinstance(x, dict)] if isinstance(ba_raw, list) else []
    st.session_state["imovel_beneficiado_texto"] = row["imovel_beneficiado_texto"] or ""
    srv_salvo_row = row["tipo_servico"] or ""
    st.session_state["tipo_servico"] = srv_salvo_row
    st.session_state["filtro_linha_credito"] = (
        normalizar_grupo_linha_credito("", srv_salvo_row) if srv_salvo_row else "TODAS AS LINHAS"
    )
    st.session_state["descricao_servico"] = row["descricao_servico"] or ""
    st.session_state["item_financiado"] = row["item_financiado"] or ""
    st.session_state["cultura"] = row["cultura"] or ""
    st.session_state["carencia"] = normalizar_espacos(row["carencia"] or "")
    st.session_state["valor_proposto"] = num_float_ou_none(row["valor_proposto"])
    st.session_state["tipo_envio_docs"] = row["tipo_envio_docs"] or ""
    st.session_state["data_envio_docs"] = row["data_envio_docs"] or ""
    st.session_state["proposta_ultima_impressao_envio"] = fmt_dt_brasilia(row.get("ultima_impressao_envio"))
    st.session_state["faixa_honorario_idx"] = int(row["faixa_honorario_idx"] or 2)
    st.session_state["desconto_extra"] = num_float_ou_none(row.get("desconto_extra"))
    st.session_state["acrescimos"] = num_float_ou_none(row["acrescimos"])
    st.session_state["forma_pagamento"] = row["forma_pagamento"] or ""
    st.session_state["num_parcelas"] = num_int_ou_none(row["num_parcelas"])
    st.session_state["avalista_nome"] = row["avalista_nome"] or ""
    st.session_state["avalista_cpf"] = fmt_doc(row["avalista_cpf"] or "")
    st.session_state["conjuge_avalista_nome"] = row["conjuge_avalista_nome"] or ""
    st.session_state["conjuge_avalista_cpf"] = fmt_doc(row["conjuge_avalista_cpf"] or "")
    cred_str = row["credito_tipo"] or ""
    st.session_state["credito_tipo"] = cred_str
    mods_lidas = [m.strip().upper() for m in cred_str.split(",") if m.strip()]
    st.session_state["credito_modalidades"] = [m for m in TIPOS_CREDITO_PESSOAL_PADRAO if m in mods_lidas]
    st.session_state["credito_valor"] = num_float_ou_none(row["credito_valor"])
    st.session_state["beneficio_valor"] = num_float_ou_none(row["beneficio_valor"])
    st.session_state["parcela_consorcio"] = num_float_ou_none(row["parcela_consorcio"])
    st.session_state["num_parcelas_consorcio"] = num_int_ou_none(row["num_parcelas_consorcio"])
    st.session_state["garantia_real_tipo"] = row.get("garantia_real_tipo") or ""
    st.session_state["garantia_real_imovel"] = row.get("garantia_real_imovel") or ""
    st.session_state["garantia_real_matricula"] = row.get("garantia_real_matricula") or ""
    st.session_state["descricao_acrescimos"] = row.get("descricao_acrescimos") or ""
    st.session_state["parecer_agencia"] = row.get("parecer_agencia") or ""
    st.session_state["observacoes_internas"] = row.get("observacoes_internas") or ""
    st.session_state["senha_gov_br"] = row.get("senha_gov_br") or ""
    st.session_state["status_proposta"] = row.get("status_proposta") or "EM ANDAMENTO"
    st.session_state["data_baixa"] = row.get("data_baixa")
    hp_raw = row.get("historico_pagamento")
    st.session_state["historico_pagamento"] = list(hp_raw) if isinstance(hp_raw, list) else []
    rec_raw = row.get("recibo_anexado")
    st.session_state["recibo_anexado"] = dict(rec_raw) if isinstance(rec_raw, dict) else {}
    gl_raw = row.get("glebas_kml")
    st.session_state["glebas_kml"] = list(gl_raw) if isinstance(gl_raw, list) else []
    ga_raw = row.get("geo_anexo")
    ga_dict = dict(ga_raw) if isinstance(ga_raw, dict) else {}
    st.session_state["geo_anexo"] = ga_dict
    st.session_state["camadas_car"] = list(ga_dict.get("camadas_car") or []) if isinstance(ga_dict.get("camadas_car"), list) else []
    ae_raw = row.get("analise_enquadramento")
    st.session_state["analise_enquadramento"] = dict(ae_raw) if isinstance(ae_raw, dict) else {}
    st.session_state["numero_car"] = row.get("numero_car") or ga_dict.get("numero_car") or ""
    st.session_state["car_consulta_dados"] = dict(ga_dict.get("car_dados") or {})
    st.session_state["geo_finalidade"] = ga_dict.get("finalidade") or ""
    st.session_state["geo_responsavel_tecnico"] = ga_dict.get("responsavel_tecnico") or ""
    st.session_state["geo_municipio"] = ga_dict.get("municipio_gleba") or ""
    st.session_state["geo_observacao_tecnica"] = ga_dict.get("observacao_tecnica") or ""
    st.session_state["checklist_docs"] = dict(row["checklist_docs"] or {})

    prod = dict(row["dados_producao"] or {})
    if prod.get("propriedades"):
        props_limpas = []
        for p in prod["propriedades"]:
            pc = _propriedade_vazia()
            # Remove lavouras_cafe vazio padrão antes de mesclar para preservar retrocompatibilidade se p não tiver
            pc.pop("lavouras_cafe", None)
            pc.update(p)
            pc["num_pes"] = num_int_ou_none(pc.get("num_pes"))
            pc["venda_2026"] = parse_moeda_br(pc.get("venda_2026"))
            pc["venda_2025"] = parse_moeda_br(pc.get("venda_2025"))
            pc["venda_2024"] = parse_moeda_br(pc.get("venda_2024"))
            _normalizar_lavouras_propriedade(pc, min_linhas=2)
            _consolidar_lavouras_propriedade(pc)
            props_limpas.append(pc)
        st.session_state["propriedades_lista"] = props_limpas
    if prod.get("semoventes"):
        s_raw = prod["semoventes"]
        st.session_state["semoventes"] = {
            "vacas_leite": num_int_ou_none(s_raw.get("vacas_leite")),
            "litros_dia": num_float_ou_none(s_raw.get("litros_dia")),
            "preco_litro": parse_moeda_br(s_raw.get("preco_litro")),
            "boi_corte": num_int_ou_none(s_raw.get("boi_corte")),
            "novilhas": num_int_ou_none(s_raw.get("novilhas")),
            "bezerros": num_int_ou_none(s_raw.get("bezerros")),
        }
    st.session_state["renda_extra_1_desc"] = prod.get("renda_extra_1_desc", "")
    st.session_state["renda_extra_1_val"] = parse_moeda_br(prod.get("renda_extra_1_val"))
    st.session_state["renda_extra_2_desc"] = prod.get("renda_extra_2_desc", "")
    st.session_state["renda_extra_2_val"] = parse_moeda_br(prod.get("renda_extra_2_val"))
    st.session_state["bens"] = prod.get("bens", "")
    st.session_state["observacoes_internas_producao"] = prod.get("observacoes_internas_producao", "")

    # Marca o estado carregado como já salvo (evita gravação desnecessária antes de editar)
    st.session_state["_ultimo_hash_salvo"] = _calcular_hash_proposta(montar_dicionario_proposta())
    st.session_state["_nav_aba"] = "📋 1. Nova Proposta & Cliente"
    _solicitar_rolagem_topo()


# ============================================================================
# 6. CÁLCULOS FINANCEIROS E SALVAMENTO (MANUAL + AUTOMÁTICO AO TROCAR DE ABA)
# ============================================================================
def montar_dicionario_proposta():
    """Calcula Honorários Cheios (2,00%), Desconto da Faixa, Total OS e Renda Bruta."""
    idx_faixa = int(st.session_state.get("faixa_honorario_idx", 2))
    info_faixa = FAIXAS_HONORARIOS_ATUAL.get(idx_faixa, FAIXAS_HONORARIOS_ATUAL.get(2, FAIXAS_HONORARIOS[2]))
    pct_final = float(info_faixa["percentual"])
    pct_desc_faixa = max(0.0, round(TAXA_CHEIA_ATUAL - pct_final, 6))

    val_prop = parse_moeda_br(st.session_state.get("valor_proposto")) or 0.0
    tem_valor = val_prop > 0
    valor_cheio_os = round(val_prop * TAXA_CHEIA_ATUAL, 2) if tem_valor else 0.0
    desconto_faixa = round(val_prop * pct_desc_faixa, 2) if tem_valor else 0.0
    desconto_extra = parse_moeda_br(st.session_state.get("desconto_extra")) or 0.0
    desconto_total = round(desconto_faixa + desconto_extra, 2)
    acresc = parse_moeda_br(st.session_state.get("acrescimos")) or 0.0

    total_os = max(0.0, round(valor_cheio_os - desconto_total + acresc, 2)) if (tem_valor or acresc > 0) else 0.0
    n_parc = num_int_ou_none(st.session_state.get("num_parcelas"))
    val_parc = round(total_os / n_parc, 2) if (n_parc and total_os > 0) else 0.0

    props = st.session_state.get("propriedades_lista") or []
    for _px in props:
        _consolidar_lavouras_propriedade(_px)
    soma_vendas = round(sum((parse_moeda_br(p.get("venda_2026")) or 0.0) for p in props), 2)
    re1_v = parse_moeda_br(st.session_state.get("renda_extra_1_val")) or 0.0
    re2_v = parse_moeda_br(st.session_state.get("renda_extra_2_val")) or 0.0
    soma_rendas_extras = round(re1_v + re2_v, 2)
    renda_bruta = round(soma_vendas + soma_rendas_extras, 2)

    item_sel = st.session_state.get("item_financiado", "")
    if item_sel == "OUTRO ITEM (DIGITAR MANUALMENTE)":
        item_final = st.session_state.get("item_financiado_custom", "").strip().upper()
    else:
        item_final = item_sel

    mun_banco_sel = st.session_state.get("banco_municipio", "")
    if mun_banco_sel == "OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)":
        banco_municipio_final = st.session_state.get("banco_municipio_custom", "").strip()
    else:
        banco_municipio_final = mun_banco_sel

    mods_sel = st.session_state.get("credito_modalidades") or []
    credito_tipo_final = ", ".join(mods_sel) if mods_sel else st.session_state.get("credito_tipo", "")

    banco_sel = st.session_state.get("banco_destino", "")
    if banco_sel == "OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)":
        banco_destino_final = st.session_state.get("banco_destino_custom", "").strip().upper()
    else:
        banco_destino_final = banco_sel

    geo_anexo_dict = sincronizar_anexo_geo() if (st.session_state.get("glebas_kml") or st.session_state.get("camadas_car")) else {}

    return {
        "proposta_id": st.session_state.get("proposta_id_edicao"),
        "sede_regularize": st.session_state.get("sede_regularize") or "MATRIZ — DIVINO (MG)",
        "local_emissao": st.session_state["local_emissao"],
        "data_proposta": st.session_state["data_proposta"],
        "parceiro": st.session_state["parceiro"],
        "banco_destino": banco_destino_final,
        "banco_municipio": banco_municipio_final,
        "bancos_adicionais": [
            {
                "banco": str(b.get("banco") or "").strip(),
                "municipio": str(b.get("municipio") or "").strip(),
                "status": str(b.get("status") or "AGUARDANDO ENVIO").strip(),
                "parecer": str(b.get("parecer") or "").strip(),
            }
            for b in (st.session_state.get("bancos_adicionais") or [])
            if isinstance(b, dict) and str(b.get("banco") or "").strip()
        ],
        "cliente_cpf": apenas_digitos(st.session_state["cliente_cpf"]),
        "cliente_nome": st.session_state["cliente_nome"].strip().upper(),
        "cliente_telefone": st.session_state["cliente_telefone"],
        "tipo_cliente": st.session_state["tipo_cliente"],
        "cep": fmt_cep(st.session_state["cep"]),
        "rua": st.session_state["rua"].strip(),
        "localidade": st.session_state["localidade"].strip(),
        "bairro": st.session_state["bairro"].strip(),
        "cidade": st.session_state["cidade"].strip(),
        "uf": st.session_state["uf"].strip().upper()[:2],
        "contabilidade_nome": st.session_state["contabilidade_nome"],
        "contabilidade_cnpj": st.session_state["contabilidade_cnpj"],
        "imovel_beneficiado_texto": st.session_state["imovel_beneficiado_texto"].strip(),
        "tipo_servico": st.session_state["tipo_servico"],
        "descricao_servico": st.session_state["descricao_servico"].strip(),
        "item_financiado": item_final,
        "cultura": st.session_state["cultura"],
        "carencia": st.session_state["carencia"],
        "valor_proposto": val_prop if tem_valor else None,
        "tipo_envio_docs": st.session_state["tipo_envio_docs"],
        "data_envio_docs": st.session_state["data_envio_docs"],
        "faixa_honorario_idx": idx_faixa,
        "percentual_honorario": pct_final,
        "percentual_desconto_faixa": pct_desc_faixa,
        "valor_cheio_os": valor_cheio_os if tem_valor else None,
        "valor_projeto_tecnico": valor_cheio_os if tem_valor else None,
        "desconto_faixa": desconto_faixa if desconto_faixa > 0 else None,
        "desconto_extra": desconto_extra if desconto_extra > 0 else None,
        "desconto": desconto_total if desconto_total > 0 else None,
        "acrescimos": acresc if acresc > 0 else None,
        "valor_total_os": total_os if (tem_valor or acresc > 0) else None,
        "forma_pagamento": st.session_state["forma_pagamento"],
        "num_parcelas": n_parc,
        "valor_parcela": val_parc if val_parc > 0 else None,
        "avalista_nome": st.session_state["avalista_nome"].strip().upper(),
        "avalista_cpf": apenas_digitos(st.session_state["avalista_cpf"]),
        "conjuge_avalista_nome": st.session_state["conjuge_avalista_nome"].strip().upper(),
        "conjuge_avalista_cpf": apenas_digitos(st.session_state["conjuge_avalista_cpf"]),
        "credito_tipo": credito_tipo_final,
        "credito_valor": parse_moeda_br(st.session_state.get("credito_valor")),
        "beneficio_valor": parse_moeda_br(st.session_state.get("beneficio_valor")),
        "parcela_consorcio": parse_moeda_br(st.session_state.get("parcela_consorcio")),
        "num_parcelas_consorcio": num_int_ou_none(st.session_state.get("num_parcelas_consorcio")),
        "garantia_real_tipo": st.session_state.get("garantia_real_tipo", "").strip(),
        "garantia_real_imovel": st.session_state.get("garantia_real_imovel", "").strip(),
        "garantia_real_matricula": st.session_state.get("garantia_real_matricula", "").strip(),
        "descricao_acrescimos": st.session_state.get("descricao_acrescimos", "").strip(),
        "parecer_agencia": st.session_state.get("parecer_agencia", "").strip(),
        "observacoes_internas": st.session_state.get("observacoes_internas", "").strip(),
        "senha_gov_br": st.session_state.get("senha_gov_br", "").strip(),
        "status_proposta": st.session_state.get("status_proposta") or "EM ANDAMENTO",
        "data_baixa": st.session_state.get("data_baixa"),
        "historico_pagamento": st.session_state.get("historico_pagamento") or [],
        "recibo_anexado": st.session_state.get("recibo_anexado") or {},
        "numero_car": st.session_state.get("numero_car", "").strip(),
        "glebas_kml": st.session_state.get("glebas_kml") or [],
        "camadas_car": st.session_state.get("camadas_car") or [],
        "geo_anexo": geo_anexo_dict,
        "analise_enquadramento": st.session_state.get("analise_enquadramento") or {},
        "checklist_docs": st.session_state.get("checklist_docs", {}),
        "dados_producao": {
            "propriedades": props,
            "semoventes": st.session_state.get("semoventes", {}),
            "renda_extra_1_desc": st.session_state.get("renda_extra_1_desc", ""),
            "renda_extra_1_val": parse_moeda_br(st.session_state.get("renda_extra_1_val")),
            "renda_extra_2_desc": st.session_state.get("renda_extra_2_desc", ""),
            "renda_extra_2_val": parse_moeda_br(st.session_state.get("renda_extra_2_val")),
            "bens": st.session_state.get("bens", ""),
            "observacoes_internas_producao": st.session_state.get("observacoes_internas_producao", "").strip(),
        },
        "soma_vendas_2026": soma_vendas if soma_vendas > 0 else None,
        "soma_rendas_extras": soma_rendas_extras if soma_rendas_extras > 0 else None,
        "renda_bruta_anual": renda_bruta if renda_bruta > 0 else None,
    }


def salvar_tudo_no_banco(silencioso=False):
    """Salva Cliente, Propriedades e Proposta de forma atômica no PostgreSQL."""
    sincronizar_widgets_para_estado()

    if not tem_permissao("criar_editar_proposta"):
        if not silencioso:
            st.error("⛔ Seu usuário tem autorização apenas de consulta. Solicite ao Administrador para liberar gravação.")
        return None

    pid_edit_check = st.session_state.get("proposta_id_edicao")
    dono_prop = str(st.session_state.get("proposta_criado_por") or "").strip().lower()
    if pid_edit_check and dono_prop and dono_prop != usuario_atual and not tem_permissao("editar_proposta_outros"):
        if not silencioso:
            st.error(f"⛔ Esta proposta pertence a '{dono_prop}'. Você não tem autorização para editar propostas de outros atendentes.")
        return None

    if not pode_dar_desconto_os() and not pid_edit_check:
        definir_campo("faixa_honorario_idx", 2, atualizar_widget=False)
        definir_campo("desconto_extra", None, atualizar_widget=False)

    d = montar_dicionario_proposta()
    ok_cpf, msg_cpf, _ = validar_cpf_cnpj(d["cliente_cpf"], permitir_vazio=False)
    if not ok_cpf:
        if not silencioso:
            st.error(f"❌ {msg_cpf}")
        return None
    if not d["cliente_nome"]:
        if not silencioso:
            st.error("❌ Preencha o Nome Completo do Produtor antes de salvar.")
        return None

    ok_tel, msg_tel, dig_tel = validar_telefone_br(d["cliente_telefone"], permitir_vazio=True)
    if not ok_tel:
        if not silencioso:
            st.error(f"❌ {msg_tel}")
        return None
    if dig_tel:
        d["cliente_telefone"] = fmt_telefone(dig_tel)

    ok_aval, msg_aval, _ = validar_cpf_cnpj(d["avalista_cpf"], permitir_vazio=True)
    if not ok_aval:
        if not silencioso:
            st.error(f"❌ Avalista — {msg_aval}")
        return None

    ok_conj, msg_conj, _ = validar_cpf_cnpj(d["conjuge_avalista_cpf"], permitir_vazio=True, somente_cpf=True)
    if not ok_conj:
        if not silencioso:
            st.error(f"❌ Cônjuge do Avalista — {msg_conj}")
        return None

    with engine.begin() as conn:
        cont_id = None
        if d["contabilidade_nome"]:
            res_c = conn.execute(
                text("SELECT id FROM contabilidades WHERE nome = :n"),
                {"n": d["contabilidade_nome"]},
            ).first()
            if res_c:
                cont_id = res_c[0]

        # Garante que usuários restritos gravem exclusivamente na própria unidade (Admins e Supervisores acessam todas)
        if not pode_acessar_todas_unidades():
            d["sede_regularize"] = unidade_usuario_logado()
            st.session_state["sede_regularize"] = d["sede_regularize"]

        conn.execute(
            text("""
                INSERT INTO clientes (
                    cpf_cnpj, nome, telefone, tipo_cliente, cep, rua,
                    localidade, bairro, cidade, uf, contabilidade_id, sede_unidade, atualizado_em
                ) VALUES (
                    :cpf, :nome, :tel, :tipo, :cep, :rua,
                    :loc, :bairro, :cid, :uf, :cont_id, :sede_u, NOW()
                )
                ON CONFLICT (cpf_cnpj) DO UPDATE SET
                    nome = EXCLUDED.nome,
                    telefone = EXCLUDED.telefone,
                    tipo_cliente = EXCLUDED.tipo_cliente,
                    cep = EXCLUDED.cep,
                    rua = EXCLUDED.rua,
                    localidade = EXCLUDED.localidade,
                    bairro = EXCLUDED.bairro,
                    cidade = EXCLUDED.cidade,
                    uf = EXCLUDED.uf,
                    contabilidade_id = EXCLUDED.contabilidade_id,
                    sede_unidade = COALESCE(NULLIF(clientes.sede_unidade, ''), EXCLUDED.sede_unidade),
                    atualizado_em = NOW()
            """),
            {
                "cpf": d["cliente_cpf"], "nome": d["cliente_nome"],
                "tel": d["cliente_telefone"], "tipo": d["tipo_cliente"],
                "cep": d["cep"], "rua": d["rua"], "loc": d["localidade"],
                "bairro": d["bairro"], "cid": d["cidade"], "uf": d["uf"],
                "cont_id": cont_id, "sede_u": d["sede_regularize"],
            },
        )

        prop_benef_id = None
        for idx, p in enumerate(d["dados_producao"]["propriedades"]):
            nome_p = str(p.get("nome") or "").strip()
            if not nome_p:
                continue
            mat_p = str(p.get("matricula") or "").strip()
            res_p = conn.execute(
                text("""
                    INSERT INTO propriedades (
                        cliente_cpf_cnpj, nome_propriedade, matricula,
                        num_pes_cafe, espacamento, variedades, idade_lavoura, atualizado_em
                    ) VALUES (
                        :cpf, :nome, :mat, :pes, :esp, :var, :idade, NOW()
                    )
                    ON CONFLICT (cliente_cpf_cnpj, nome_propriedade, matricula) DO UPDATE SET
                        num_pes_cafe = EXCLUDED.num_pes_cafe,
                        espacamento = EXCLUDED.espacamento,
                        variedades = EXCLUDED.variedades,
                        idade_lavoura = EXCLUDED.idade_lavoura,
                        atualizado_em = NOW()
                    RETURNING id
                """),
                {
                    "cpf": d["cliente_cpf"], "nome": nome_p, "mat": mat_p,
                    "pes": num_int_ou_none(p.get("num_pes")),
                    "esp": str(p.get("espacamento") or ""),
                    "var": str(p.get("variedades") or ""),
                    "idade": str(p.get("idade") or ""),
                },
            ).first()
            if idx == 0 and res_p:
                prop_benef_id = res_p[0]

        if not pode_dar_desconto_os() and pid_edit_check:
            row_desc = conn.execute(
                text("SELECT faixa_honorario_idx, desconto_extra FROM propostas WHERE id = :pid"),
                {"pid": int(pid_edit_check)},
            ).mappings().first()
            if row_desc:
                f_idx_db = int(row_desc["faixa_honorario_idx"] or 2)
                d_ext_db = num_float_ou_none(row_desc["desconto_extra"])
            else:
                f_idx_db = 2
                d_ext_db = None
            definir_campo("faixa_honorario_idx", f_idx_db, atualizar_widget=False)
            definir_campo("desconto_extra", d_ext_db, atualizar_widget=False)
            d = montar_dicionario_proposta()

        params_prop = {
            "data_proposta": d["data_proposta"] or hoje_brasilia(),
            "sede_regularize": d["sede_regularize"],
            "local_emissao": d["local_emissao"],
            "parceiro": d["parceiro"],
            "banco_destino": d["banco_destino"],
            "banco_municipio": d["banco_municipio"],
            "bancos_adicionais": json.dumps(d.get("bancos_adicionais") or [], ensure_ascii=False),
            "cliente_cpf_cnpj": d["cliente_cpf"],
            "propriedade_beneficiada_id": prop_benef_id,
            "imovel_beneficiado_texto": d["imovel_beneficiado_texto"],
            "tipo_servico": d["tipo_servico"],
            "descricao_servico": d["descricao_servico"],
            "item_financiado": d["item_financiado"],
            "cultura": d["cultura"],
            "carencia": d["carencia"],
            "valor_proposto": float(d["valor_proposto"] or 0),
            "tipo_envio_docs": d["tipo_envio_docs"],
            "data_envio_docs": d["data_envio_docs"],
            "faixa_honorario_idx": d["faixa_honorario_idx"],
            "percentual_honorario": d["percentual_honorario"],
            "valor_cheio_os": float(d["valor_cheio_os"] or 0),
            "valor_projeto_tecnico": float(d["valor_cheio_os"] or 0),
            "desconto_faixa": float(d["desconto_faixa"] or 0),
            "desconto_extra": float(d["desconto_extra"] or 0),
            "desconto": float(d["desconto"] or 0),
            "acrescimos": float(d["acrescimos"] or 0),
            "valor_total_os": float(d["valor_total_os"] or 0),
            "forma_pagamento": d["forma_pagamento"],
            "num_parcelas": int(d["num_parcelas"] or 0),
            "valor_parcela": float(d["valor_parcela"] or 0),
            "avalista_nome": d["avalista_nome"],
            "avalista_cpf": d["avalista_cpf"],
            "conjuge_avalista_nome": d["conjuge_avalista_nome"],
            "conjuge_avalista_cpf": d["conjuge_avalista_cpf"],
            "credito_tipo": d["credito_tipo"],
            "credito_valor": float(d["credito_valor"] or 0),
            "beneficio_valor": float(d["beneficio_valor"] or 0),
            "parcela_consorcio": float(d["parcela_consorcio"] or 0),
            "num_parcelas_consorcio": int(d["num_parcelas_consorcio"] or 0),
            "garantia_real_tipo": d["garantia_real_tipo"],
            "garantia_real_imovel": d["garantia_real_imovel"],
            "garantia_real_matricula": d["garantia_real_matricula"],
            "descricao_acrescimos": d["descricao_acrescimos"],
            "parecer_agencia": d["parecer_agencia"],
            "observacoes_internas": d["observacoes_internas"],
            "senha_gov_br": d["senha_gov_br"],
            "numero_car": d["numero_car"],
            "glebas_kml": json.dumps(d["glebas_kml"], ensure_ascii=False),
            "geo_anexo": json.dumps(d["geo_anexo"], ensure_ascii=False),
            "checklist_docs": json.dumps(d["checklist_docs"], ensure_ascii=False),
            "dados_producao": json.dumps(d["dados_producao"], ensure_ascii=False),
            "renda_bruta_anual": float(d["renda_bruta_anual"] or 0),
            "criado_por": usuario_atual,
            "atualizado_por": usuario_atual,
        }

        pid_edit = st.session_state.get("proposta_id_edicao")
        # Se ainda não há ID em edição, verifica se já existe proposta para este cliente
        # e ATUALIZA/SUBSTITUI automaticamente em vez de criar duplicata!
        if pid_edit and not pode_acessar_todas_unidades():
            row_sede_chk = conn.execute(
                text("SELECT COALESCE(NULLIF(sede_regularize, ''), 'MATRIZ — DIVINO (MG)') AS sede_r FROM propostas WHERE id = :pid"),
                {"pid": int(pid_edit)},
            ).mappings().first()
            if row_sede_chk and not usuario_pode_acessar_sede(row_sede_chk["sede_r"]):
                if not silencioso:
                    st.error(f"⛔ Acesso negado: a Proposta #{pid_edit} pertence à unidade {row_sede_chk['sede_r']}.")
                return None

        if not pid_edit:
            row_exist = conn.execute(
                text("""
                    SELECT id, criado_por
                    FROM propostas
                    WHERE cliente_cpf_cnpj = :cpf
                      AND COALESCE(NULLIF(sede_regularize, ''), 'MATRIZ — DIVINO (MG)') = :sede_r
                    ORDER BY id DESC
                    LIMIT 1
                """),
                {"cpf": d["cliente_cpf"], "sede_r": d["sede_regularize"]},
            ).mappings().first()
            if row_exist:
                dono_ex = str(row_exist.get("criado_por") or "").strip().lower()
                if dono_ex and dono_ex != usuario_atual and not tem_permissao("editar_proposta_outros"):
                    if not silencioso:
                        st.error(f"⛔ Já existe a Proposta #{row_exist['id']} deste cliente pertencente a '{dono_ex}'. Você não tem autorização para sobrescrever propostas de outros atendentes.")
                    return None
                pid_edit = int(row_exist["id"])
                st.session_state["proposta_id_edicao"] = pid_edit
                st.session_state["proposta_criado_por"] = dono_ex or usuario_atual

        if pid_edit:
            params_prop["pid"] = int(pid_edit)
            conn.execute(
                text("""
                    UPDATE propostas SET
                        sede_regularize = :sede_regularize,
                        data_proposta = :data_proposta, local_emissao = :local_emissao,
                        parceiro = :parceiro, banco_destino = :banco_destino,
                        banco_municipio = :banco_municipio,
                        bancos_adicionais = CAST(:bancos_adicionais AS jsonb),
                        cliente_cpf_cnpj = :cliente_cpf_cnpj,
                        propriedade_beneficiada_id = :propriedade_beneficiada_id,
                        imovel_beneficiado_texto = :imovel_beneficiado_texto,
                        tipo_servico = :tipo_servico, descricao_servico = :descricao_servico,
                        item_financiado = :item_financiado, cultura = :cultura,
                        carencia = :carencia, valor_proposto = :valor_proposto,
                        tipo_envio_docs = :tipo_envio_docs, data_envio_docs = :data_envio_docs,
                        faixa_honorario_idx = :faixa_honorario_idx,
                        percentual_honorario = :percentual_honorario,
                        valor_cheio_os = :valor_cheio_os,
                        valor_projeto_tecnico = :valor_projeto_tecnico,
                        desconto_faixa = :desconto_faixa,
                        desconto_extra = :desconto_extra,
                        desconto = :desconto, acrescimos = :acrescimos,
                        valor_total_os = :valor_total_os, forma_pagamento = :forma_pagamento,
                        num_parcelas = :num_parcelas, valor_parcela = :valor_parcela,
                        avalista_nome = :avalista_nome, avalista_cpf = :avalista_cpf,
                        conjuge_avalista_nome = :conjuge_avalista_nome,
                        conjuge_avalista_cpf = :conjuge_avalista_cpf,
                        credito_tipo = :credito_tipo, credito_valor = :credito_valor,
                        beneficio_valor = :beneficio_valor,
                        parcela_consorcio = :parcela_consorcio,
                        num_parcelas_consorcio = :num_parcelas_consorcio,
                        garantia_real_tipo = :garantia_real_tipo,
                        garantia_real_imovel = :garantia_real_imovel,
                        garantia_real_matricula = :garantia_real_matricula,
                        descricao_acrescimos = :descricao_acrescimos,
                        parecer_agencia = :parecer_agencia,
                        observacoes_internas = :observacoes_internas,
                        senha_gov_br = :senha_gov_br,
                        numero_car = :numero_car,
                        glebas_kml = CAST(:glebas_kml AS jsonb),
                        geo_anexo = CAST(:geo_anexo AS jsonb),
                        checklist_docs = CAST(:checklist_docs AS jsonb),
                        dados_producao = CAST(:dados_producao AS jsonb),
                        renda_bruta_anual = :renda_bruta_anual,
                        atualizado_em = NOW(),
                        atualizado_por = :atualizado_por
                    WHERE id = :pid
                """),
                params_prop,
            )
            pid_final = pid_edit
        else:
            pid_final = conn.execute(
                text("""
                    INSERT INTO propostas (
                        sede_regularize, data_proposta, local_emissao, parceiro, banco_destino, banco_municipio, bancos_adicionais,
                        cliente_cpf_cnpj, propriedade_beneficiada_id, imovel_beneficiado_texto,
                        tipo_servico, descricao_servico, item_financiado, cultura, carencia,
                        valor_proposto, tipo_envio_docs, data_envio_docs,
                        faixa_honorario_idx, percentual_honorario, valor_cheio_os,
                        valor_projeto_tecnico, desconto_faixa, desconto_extra,
                        desconto, acrescimos, valor_total_os, forma_pagamento,
                        num_parcelas, valor_parcela, avalista_nome, avalista_cpf,
                        conjuge_avalista_nome, conjuge_avalista_cpf,
                        credito_tipo, credito_valor, beneficio_valor,
                        parcela_consorcio, num_parcelas_consorcio,
                        garantia_real_tipo, garantia_real_imovel, garantia_real_matricula,
                        descricao_acrescimos, parecer_agencia, observacoes_internas,
                        senha_gov_br, numero_car, glebas_kml, geo_anexo,
                        checklist_docs, dados_producao, renda_bruta_anual, criado_por,
                        atualizado_em, atualizado_por
                    ) VALUES (
                        :sede_regularize, :data_proposta, :local_emissao, :parceiro, :banco_destino, :banco_municipio, CAST(:bancos_adicionais AS jsonb),
                        :cliente_cpf_cnpj, :propriedade_beneficiada_id, :imovel_beneficiado_texto,
                        :tipo_servico, :descricao_servico, :item_financiado, :cultura, :carencia,
                        :valor_proposto, :tipo_envio_docs, :data_envio_docs,
                        :faixa_honorario_idx, :percentual_honorario, :valor_cheio_os,
                        :valor_projeto_tecnico, :desconto_faixa, :desconto_extra,
                        :desconto, :acrescimos, :valor_total_os, :forma_pagamento,
                        :num_parcelas, :valor_parcela, :avalista_nome, :avalista_cpf,
                        :conjuge_avalista_nome, :conjuge_avalista_cpf,
                        :credito_tipo, :credito_valor, :beneficio_valor,
                        :parcela_consorcio, :num_parcelas_consorcio,
                        :garantia_real_tipo, :garantia_real_imovel, :garantia_real_matricula,
                        :descricao_acrescimos, :parecer_agencia, :observacoes_internas,
                        :senha_gov_br, :numero_car, CAST(:glebas_kml AS jsonb), CAST(:geo_anexo AS jsonb),
                        CAST(:checklist_docs AS jsonb), CAST(:dados_producao AS jsonb),
                        :renda_bruta_anual, :criado_por,
                        NOW(), :atualizado_por
                    ) RETURNING id
                """),
                params_prop,
            ).scalar()
            st.session_state["proposta_id_edicao"] = pid_final
            st.session_state["proposta_criado_por"] = usuario_atual

    st.session_state["_ultimo_hash_salvo"] = _calcular_hash_proposta(d)
    st.session_state["_autosave_pendente"] = False
    agora_br = datetime.now(FUSO_BRASILIA)
    hora_agora = agora_br.strftime("%H:%M:%S")
    st.session_state["proposta_atualizado_em"] = agora_br.strftime("%d/%m/%Y %H:%M")
    st.session_state["proposta_atualizado_por"] = fmt_usuario_historico(
        usuario_atual,
        st.session_state.get("usuario_nome") or "",
    )
    st.session_state["_ultimo_autosave_txt"] = f"Proposta #{pid_final} salva às {hora_agora}"
    return pid_final


def carregar_dados_proposta_para_recibo(proposta_id):
    """Carrega dados completos da proposta + cliente do banco para imprimir o Recibo Anexado sob demanda."""
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT p.*,
                       c.nome AS cli_nome,
                       c.telefone AS cli_telefone,
                       c.tipo_cliente AS cli_tipo,
                       COALESCE(c.cidade, '') AS cli_cidade,
                       COALESCE(c.uf, '') AS cli_uf
                FROM propostas p
                LEFT JOIN clientes c ON c.cpf_cnpj = p.cliente_cpf_cnpj
                WHERE p.id = :pid
            """),
            {"pid": int(proposta_id)},
        ).mappings().first()
    if not row:
        return None
    if not usuario_pode_acessar_sede(row.get("sede_regularize")):
        return None

    hist_p = row.get("historico_pagamento")
    hist_p = list(hist_p) if isinstance(hist_p, list) else []
    rec_a = row.get("recibo_anexado")
    rec_a = dict(rec_a) if isinstance(rec_a, dict) else {}

    return {
        "proposta_id": int(row["id"]),
        "local_emissao": row.get("local_emissao") or EMPRESA_ATUAL["cidade_padrao"],
        "data_proposta": row.get("data_proposta"),
        "banco_destino": row.get("banco_destino") or "",
        "banco_municipio": row.get("banco_municipio") or "",
        "cliente_nome": row.get("cli_nome") or "",
        "cliente_cpf": row.get("cliente_cpf_cnpj") or "",
        "cliente_telefone": row.get("cli_telefone") or "",
        "tipo_cliente": row.get("cli_tipo") or "",
        "imovel_beneficiado_texto": row.get("imovel_beneficiado_texto") or "",
        "tipo_servico": row.get("tipo_servico") or "",
        "item_financiado": row.get("item_financiado") or "",
        "valor_proposto": num_float_ou_none(row.get("valor_proposto")),
        "valor_total_os": num_float_ou_none(row.get("valor_total_os")) or 0.0,
        "forma_pagamento": row.get("forma_pagamento") or "",
        "status_proposta": row.get("status_proposta") or "EM ANDAMENTO",
        "data_baixa": row.get("data_baixa"),
        "sede_regularize": row.get("sede_regularize") or "MATRIZ — DIVINO (MG)",
        "cultura": row.get("cultura") or "",
        "cidade": row.get("cli_cidade") or "",
        "uf": row.get("cli_uf") or "",
        "glebas_kml": list(row.get("glebas_kml") or []) if isinstance(row.get("glebas_kml"), list) else [],
        "geo_anexo": dict(row.get("geo_anexo") or {}) if isinstance(row.get("geo_anexo"), dict) else {},
        "historico_pagamento": hist_p,
        "recibo_anexado": rec_a,
    }


def salvar_historico_pagamento_db(proposta_id, lista_pagamentos):
    """Atualiza o histórico de pagamentos de uma proposta (exclusivo Admin e Supervisor)."""
    if not eh_admin_ou_supervisor():
        raise PermissionError("Apenas Administradores e Supervisores podem registrar ou alterar pagamentos.")
    pid = int(proposta_id)
    lista_limpa = []
    for item in (lista_pagamentos or []):
        if not isinstance(item, dict):
            continue
        val_n = parse_moeda_br(item.get("valor")) or 0.0
        if val_n <= 0:
            continue
        lista_limpa.append({
            "data": str(item.get("data") or hoje_brasilia().isoformat()),
            "forma": str(item.get("forma") or "PIX").strip(),
            "valor": round(val_n, 2),
            "observacao": str(item.get("observacao") or "").strip(),
            "registrado_por": str(item.get("registrado_por") or usuario_atual).strip().lower(),
        })

    with engine.begin() as conn:
        row_cur = conn.execute(
            text("SELECT status_proposta, data_baixa, valor_total_os, recibo_anexado, COALESCE(NULLIF(sede_regularize, ''), 'MATRIZ — DIVINO (MG)') AS sede_regularize FROM propostas WHERE id = :pid"),
            {"pid": pid},
        ).mappings().first()
        if row_cur and not usuario_pode_acessar_sede(row_cur.get("sede_regularize")):
            raise PermissionError("Acesso negado: esta proposta pertence a outra unidade do escritório.")
        rec_upd = dict(row_cur["recibo_anexado"] or {}) if (row_cur and isinstance(row_cur.get("recibo_anexado"), dict)) else {}
        if row_cur and row_cur.get("status_proposta") == "FINALIZADA":
            soma_p = round(sum(p["valor"] for p in lista_limpa), 2)
            rec_upd.update({
                "numero_recibo": rec_upd.get("numero_recibo") or f"REC-{pid:05d}",
                "proposta_id": pid,
                "data_baixa": str(row_cur.get("data_baixa") or hoje_brasilia().isoformat()),
                "valor_total_os": float(row_cur.get("valor_total_os") or 0.0),
                "total_pago": soma_p if soma_p > 0 else float(row_cur.get("valor_total_os") or 0.0),
                "historico_pagamento": lista_limpa,
                "anexado": True,
                "atualizado_em": datetime.now(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M"),
            })
        conn.execute(
            text("""
                UPDATE propostas
                SET historico_pagamento = CAST(:hp AS jsonb),
                    recibo_anexado = CAST(:rec AS jsonb),
                    atualizado_em = NOW(),
                    atualizado_por = :u
                WHERE id = :pid
            """),
            {
                "hp": json.dumps(lista_limpa, ensure_ascii=False),
                "rec": json.dumps(rec_upd, ensure_ascii=False),
                "u": usuario_atual,
                "pid": pid,
            },
        )

    if st.session_state.get("proposta_id_edicao") == pid:
        st.session_state["historico_pagamento"] = lista_limpa
        if rec_upd:
            st.session_state["recibo_anexado"] = rec_upd
    return lista_limpa


def finalizar_proposta_e_anexar_recibo_db(proposta_id, data_baixa, forma_padrao="PIX", obs_baixa=""):
    """
    Marca a proposta como FINALIZADA com a respectiva Data de Baixa, garante o registro
    no histórico de pagamentos e gera/anexa automaticamente o Recibo oficial à proposta
    (exclusivo Admin e Supervisor; impressão sob demanda).
    """
    if not eh_admin_ou_supervisor():
        raise PermissionError("Apenas Administradores e Supervisores podem finalizar propostas e anexar recibos.")
    pid = int(proposta_id)
    dt_b = data_baixa if isinstance(data_baixa, date) else hoje_brasilia()
    dt_b_iso = dt_b.isoformat()

    with engine.begin() as conn:
        row = conn.execute(
            text("""
                SELECT p.id, p.valor_total_os, p.forma_pagamento, p.historico_pagamento,
                       COALESCE(NULLIF(p.sede_regularize, ''), 'MATRIZ — DIVINO (MG)') AS sede_regularize,
                       COALESCE(c.nome, '') AS cli_nome
                FROM propostas p
                LEFT JOIN clientes c ON c.cpf_cnpj = p.cliente_cpf_cnpj
                WHERE p.id = :pid
            """),
            {"pid": pid},
        ).mappings().first()
        if not row:
            return None
        if not usuario_pode_acessar_sede(row.get("sede_regularize")):
            raise PermissionError("Acesso negado: você só pode finalizar propostas da sua própria unidade.")

        val_os = round(float(row.get("valor_total_os") or 0.0), 2)
        hist_p = list(row.get("historico_pagamento") or []) if isinstance(row.get("historico_pagamento"), list) else []
        soma_ja_pago = round(sum((parse_moeda_br(x.get("valor")) or 0.0) for x in hist_p if isinstance(x, dict)), 2)

        # Se ainda não há pagamentos lançados (ou há saldo remanescente na quitação), cria o lançamento da baixa automaticamente
        if not hist_p and val_os > 0:
            hist_p.append({
                "data": dt_b_iso,
                "forma": str(forma_padrao or row.get("forma_pagamento") or "PIX").strip(),
                "valor": val_os,
                "observacao": str(obs_baixa or "Quitação integral — Baixa da Proposta").strip(),
                "registrado_por": usuario_atual,
            })
            soma_ja_pago = val_os
        elif val_os > 0 and soma_ja_pago < val_os and obs_baixa != "__NAO_COMPLETAR__":
            saldo_rest = round(val_os - soma_ja_pago, 2)
            if saldo_rest >= 0.01:
                hist_p.append({
                    "data": dt_b_iso,
                    "forma": str(forma_padrao or "PIX").strip(),
                    "valor": saldo_rest,
                    "observacao": str(obs_baixa or "Quitação do saldo na Data de Baixa").strip(),
                    "registrado_por": usuario_atual,
                })
                soma_ja_pago = round(soma_ja_pago + saldo_rest, 2)

        num_recibo = f"REC-{pid:05d}"
        agora_br_txt = datetime.now(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M")
        recibo_json = {
            "numero_recibo": num_recibo,
            "proposta_id": pid,
            "data_baixa": dt_b_iso,
            "valor_total_os": val_os,
            "total_pago": soma_ja_pago if soma_ja_pago > 0 else val_os,
            "historico_pagamento": hist_p,
            "finalizado_por": usuario_atual,
            "finalizado_em": agora_br_txt,
            "anexado": True,
        }

        conn.execute(
            text("""
                UPDATE propostas
                SET status_proposta = 'FINALIZADA',
                    data_baixa = :dt_b,
                    historico_pagamento = CAST(:hp AS jsonb),
                    recibo_anexado = CAST(:rec AS jsonb),
                    atualizado_em = NOW(),
                    atualizado_por = :u
                WHERE id = :pid
            """),
            {
                "dt_b": dt_b,
                "hp": json.dumps(hist_p, ensure_ascii=False),
                "rec": json.dumps(recibo_json, ensure_ascii=False),
                "u": usuario_atual,
                "pid": pid,
            },
        )

    if st.session_state.get("proposta_id_edicao") == pid:
        st.session_state["status_proposta"] = "FINALIZADA"
        st.session_state["data_baixa"] = dt_b
        st.session_state["historico_pagamento"] = hist_p
        st.session_state["recibo_anexado"] = recibo_json

    registrar_auditoria(
        "FINALIZAR_PROPOSTA_RECIBO",
        f"Proposta #{pid} ({row['cli_nome']}) finalizada | Data de Baixa: {dt_b.strftime('%d/%m/%Y')} | Recibo: {num_recibo} | Pago: {fmt_moeda(recibo_json['total_pago'], vazio_se_zero=False)}",
    )
    return recibo_json


def reabrir_proposta_db(proposta_id):
    """Permite ao Administrador reabrir uma proposta finalizada para 'EM ANDAMENTO'."""
    if not eh_admin_sistema():
        raise PermissionError("Apenas Administradores podem reabrir propostas finalizadas.")
    pid = int(proposta_id)
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE propostas
                SET status_proposta = 'EM ANDAMENTO',
                    atualizado_em = NOW(),
                    atualizado_por = :u
                WHERE id = :pid
            """),
            {"u": usuario_atual, "pid": pid},
        )
    if st.session_state.get("proposta_id_edicao") == pid:
        st.session_state["status_proposta"] = "EM ANDAMENTO"
    registrar_auditoria("REABRIR_PROPOSTA", f"Proposta #{pid} reaberta para EM ANDAMENTO")


def obter_chave_api_gemini():
    """Obtém a chave GEMINI_API_KEY dos Secrets do Streamlit ou do cofre criptografado na Aba 7."""
    sec_key = str(st.secrets.get("GEMINI_API_KEY") or "").strip()
    if sec_key:
        return sec_key
    token_cfg = str((SISTEMA_ATUAL or {}).get("gemini_api_key_cofre") or "").strip()
    if token_cfg:
        dec = descriptografar_senha_cofre(token_cfg)
        if dec:
            return dec.strip()
    return ""


def _validar_acesso_proposta_unidade(proposta_id):
    """Confere se o usuário atual pode acessar a proposta pela regra de isolamento de unidades."""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT COALESCE(NULLIF(sede_regularize, ''), 'MATRIZ — DIVINO (MG)') AS sede_r FROM propostas WHERE id = :pid"),
            {"pid": int(proposta_id)},
        ).mappings().first()
    if not row:
        return False
    return usuario_pode_acessar_sede(row["sede_r"])


@st.cache_data(ttl=120)
def _listar_documentos_proposta_cached(proposta_id):
    """Consulta rápida (em cache) apenas dos metadados leves dos documentos — NUNCA baixa BYTEA."""
    pid = int(proposta_id)
    cols = (
        "id, proposta_id, categoria, tipo_documento, nome_arquivo, mime_type, tamanho_bytes, "
        "data_emissao, data_validade, status_analise, analise_ia, observacao, enviado_por, enviado_em"
    )
    with engine.connect() as conn:
        rows = conn.execute(
            text(f"SELECT {cols} FROM proposta_documentos WHERE proposta_id = :pid ORDER BY id DESC"),
            {"pid": pid},
        ).mappings().all()
    resultado = []
    for r in rows:
        item = dict(r)
        item["analise_ia"] = dict(item.get("analise_ia") or {}) if isinstance(item.get("analise_ia"), dict) else {}
        resultado.append(item)
    return resultado


def listar_documentos_proposta_db(proposta_id, incluir_bytes=False):
    """Lista os documentos anexados a uma proposta (respeitando isolamento de unidades)."""
    if not proposta_id:
        return []
    pid = int(proposta_id)
    if not _validar_acesso_proposta_unidade(pid):
        return []
    if not incluir_bytes:
        return [dict(x) for x in _listar_documentos_proposta_cached(pid)]

    cols = (
        "id, proposta_id, categoria, tipo_documento, nome_arquivo, mime_type, tamanho_bytes, "
        "data_emissao, data_validade, status_analise, analise_ia, observacao, enviado_por, enviado_em, conteudo_bytes"
    )
    with engine.connect() as conn:
        rows = conn.execute(
            text(f"SELECT {cols} FROM proposta_documentos WHERE proposta_id = :pid ORDER BY id DESC"),
            {"pid": pid},
        ).mappings().all()
    resultado = []
    for r in rows:
        item = dict(r)
        if isinstance(item.get("conteudo_bytes"), memoryview):
            item["conteudo_bytes"] = item["conteudo_bytes"].tobytes()
        item["analise_ia"] = dict(item.get("analise_ia") or {}) if isinstance(item.get("analise_ia"), dict) else {}
        resultado.append(item)
    return resultado


@st.cache_data(ttl=300)
def _obter_documento_bytes_cached(doc_id):
    """Carrega os bytes de um único documento sob demanda e mantém em cache temporário."""
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT pd.*, COALESCE(NULLIF(p.sede_regularize, ''), 'MATRIZ — DIVINO (MG)') AS sede_r
                FROM proposta_documentos pd
                JOIN propostas p ON p.id = pd.proposta_id
                WHERE pd.id = :did
            """),
            {"did": int(doc_id)},
        ).mappings().first()
    if not row:
        return None
    item = dict(row)
    if isinstance(item.get("conteudo_bytes"), memoryview):
        item["conteudo_bytes"] = item["conteudo_bytes"].tobytes()
    item["analise_ia"] = dict(item.get("analise_ia") or {}) if isinstance(item.get("analise_ia"), dict) else {}
    return item


def obter_documento_completo_db(doc_id):
    """Carrega um documento específico com seus bytes (validando unidade)."""
    item = _obter_documento_bytes_cached(int(doc_id))
    if not item or not usuario_pode_acessar_sede(item.get("sede_r")):
        return None
    return dict(item)


def salvar_lote_documentos_proposta_db(proposta_id, itens_lote):
    """
    Salva VÁRIOS documentos de uma só vez em 1 ÚNICA TRANSAÇÃO atômica no PostgreSQL:
    - Otimiza imagens e valida formatos em memória antes de abrir conexão;
    - Executa INSERT em lote;
    - Marca todos os itens correspondentes do Checklist de uma vez;
    - Registra 1 único evento consolidado no Log de Auditoria.
    Retorna (lista_ids_criados, erros_lista).
    """
    if not tem_permissao("criar_editar_proposta"):
        raise PermissionError("Seu perfil não possui permissão para anexar documentos.")
    pid = int(proposta_id)
    if not _validar_acesso_proposta_unidade(pid):
        raise PermissionError("Acesso negado: esta proposta pertence a outra unidade do escritório.")

    preparados = []
    erros = []
    chaves_checklist_marcar = []

    for it in (itens_lote or []):
        nome_arq = str(it.get("nome_arquivo") or "").strip()
        raw_b = it.get("raw_bytes") or b""
        mime_in = str(it.get("mime_type") or "")
        tipo_doc = str(it.get("tipo_documento") or "").strip()
        cat_in = str(it.get("categoria") or "").strip()

        if not tipo_doc:
            det = identificar_documento_automatico(nome_arq, mime_in, raw_b, categoria_forcada=cat_in or None)
            tipo_doc = det["tipo_documento"]
            if not cat_in:
                cat_in = det["categoria"]

        cfg_doc = CATALOGO_DOCS_ANEXOS.get(tipo_doc) or {}
        cat_final = cat_in or cfg_doc.get("categoria") or "OUTROS"

        try:
            mime_ok, bytes_ok = preparar_arquivo_para_upload(nome_arq, mime_in, raw_b)
        except Exception as exc_prep:
            erros.append(f"{nome_arq}: {exc_prep}")
            continue

        preparados.append({
            "pid": pid,
            "cat": cat_final[:40],
            "tipo": tipo_doc[:140],
            "nome": nome_arq[:255],
            "mime": mime_ok,
            "tam": len(bytes_ok),
            "dados": bytes_ok,
            "dt_e": it.get("data_emissao"),
            "dt_v": it.get("data_validade"),
            "obs": str(it.get("observacao") or "").strip(),
            "usr": usuario_atual,
        })
        chk_k = cfg_doc.get("checklist_key") or ""
        if chk_k and chk_k not in chaves_checklist_marcar:
            chaves_checklist_marcar.append(chk_k)

    if not preparados:
        return [], erros

    ids_criados = []
    sql_ins_doc = text("""
        INSERT INTO proposta_documentos (
            proposta_id, categoria, tipo_documento, nome_arquivo, mime_type,
            tamanho_bytes, conteudo_bytes, data_emissao, data_validade,
            status_analise, analise_ia, observacao, enviado_por, enviado_em
        ) VALUES (
            :pid, :cat, :tipo, :nome, :mime,
            :tam, :dados, :dt_e, :dt_v,
            'PENDENTE', '{}'::jsonb, :obs, :usr, NOW()
        ) RETURNING id
    """)

    with engine.begin() as conn:
        for p_row in preparados:
            new_id = conn.execute(sql_ins_doc, p_row).scalar()
            if new_id:
                ids_criados.append(int(new_id))

        if chaves_checklist_marcar:
            row_chk = conn.execute(
                text("SELECT COALESCE(checklist_docs, '{}'::jsonb) AS chk FROM propostas WHERE id = :pid"),
                {"pid": pid},
            ).mappings().first()
            chk_db = dict(row_chk["chk"] or {}) if row_chk else {}
            for ck in chaves_checklist_marcar:
                chk_db[ck] = True
            conn.execute(
                text("""
                    UPDATE propostas
                    SET checklist_docs = CAST(:chk AS jsonb),
                        atualizado_em = NOW(),
                        atualizado_por = :u
                    WHERE id = :pid
                """),
                {"chk": json.dumps(chk_db, ensure_ascii=False), "u": usuario_atual, "pid": pid},
            )

    _listar_documentos_proposta_cached.clear()

    if st.session_state.get("proposta_id_edicao") == pid and chaves_checklist_marcar:
        for ck in chaves_checklist_marcar:
            st.session_state.setdefault("checklist_docs", {})[ck] = True
            st.session_state.setdefault("_pendentes_chk_widgets", []).append(ck)

    resumo_arqs = ", ".join(f"{p['tipo']} ({p['nome']})" for p in preparados[:6])
    if len(preparados) > 6:
        resumo_arqs += f" +{len(preparados) - 6} arquivo(s)"
    registrar_auditoria("ANEXAR_LOTE_DOCUMENTOS", f"Proposta #{pid} | {len(preparados)} doc(s): {resumo_arqs}")

    # Se algum arquivo anexado for CAR (ou contiver número oficial do CAR), puxa automaticamente
    # para a Demarcação Georreferenciada e dispara a consulta no SICAR!
    candidatos_car_lote = [
        {"nome_arquivo": p["nome"], "raw_bytes": p["dados"]}
        for p in preparados
        if p["tipo"] == "CAR" or "CAR" in p["nome"].upper() or "SICAR" in p["nome"].upper()
    ]
    if candidatos_car_lote:
        processar_car_automatico_para_georreferenciamento(pid, candidatos_car_lote)

    return ids_criados, erros


def salvar_documento_proposta_db(proposta_id, tipo_documento, nome_arquivo, mime_type, raw_bytes, data_emissao=None, data_validade=None, observacao=""):
    """Wrapper compatível para salvar 1 documento usando o mesmo motor em lote otimizado."""
    ids, errs = salvar_lote_documentos_proposta_db(
        proposta_id,
        [{
            "tipo_documento": tipo_documento,
            "nome_arquivo": nome_arquivo,
            "mime_type": mime_type,
            "raw_bytes": raw_bytes,
            "data_emissao": data_emissao,
            "data_validade": data_validade,
            "observacao": observacao,
        }],
    )
    if errs and not ids:
        raise ValueError(errs[0])
    return ids[0]


def _agendar_campo_widget_seguro(chave, valor):
    """Atualiza o estado principal e agenda o widget _w_<chave> para o início do próximo rerun."""
    st.session_state[chave] = valor
    st.session_state.setdefault("_pendentes_campos_widgets", {})[chave] = valor


def processar_car_automatico_para_georreferenciamento(proposta_id, candidatos_car):
    """
    Quando um documento CAR é anexado (ou identificado) na proposta:
      1. Extrai automaticamente o Nº oficial do CAR (UF-IBGE7-HASH32) do PDF ou nome do arquivo;
      2. Preenche e salva `numero_car` na proposta para o georreferenciamento;
      3. Dispara automaticamente a consulta georreferenciada no SICAR (`consultar_poligono_car_online`);
      4. Se localizar o perímetro oficial e a proposta ainda não possuir glebas customizadas,
         vincula automaticamente o polígono do CAR às glebas e gera o Anexo Georreferenciado!
    Retorna dict resumo ou None se nenhum código CAR foi localizado.
    """
    pid = int(proposta_id)
    cod_car_encontrado = ""
    for cand in (candidatos_car or []):
        if isinstance(cand, str):
            ok_s, cod_s, _, _ = normalizar_numero_car(cand)
            if ok_s:
                cod_car_encontrado = cod_s
                break
            extraido = extrair_numero_car_de_texto_ou_pdf(cand)
            if extraido:
                cod_car_encontrado = extraido
                break
        elif isinstance(cand, dict):
            extraido = extrair_numero_car_de_texto_ou_pdf(
                cand.get("raw_bytes") or b"",
                nome_arquivo=cand.get("nome_arquivo") or "",
            )
            if extraido:
                cod_car_encontrado = extraido
                break

    if not cod_car_encontrado:
        return None

    # Grava numero_car no banco imediatamente
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE propostas
                SET numero_car = :ncar,
                    atualizado_em = NOW(),
                    atualizado_por = :u
                WHERE id = :pid
            """),
            {"ncar": cod_car_encontrado, "u": usuario_atual, "pid": pid},
        )

    if st.session_state.get("proposta_id_edicao") == pid:
        _agendar_campo_widget_seguro("numero_car", cod_car_encontrado)

    # Dispara automaticamente a busca georreferenciada no SICAR
    ok_sicar, glebas_car, meta_car, msg_sicar = consultar_poligono_car_online(cod_car_encontrado)

    anexado_auto = False
    if ok_sicar and glebas_car and st.session_state.get("proposta_id_edicao") == pid:
        st.session_state["car_consulta_dados"] = meta_car
        if meta_car.get("municipio_uf") and not st.session_state.get("geo_municipio"):
            _agendar_campo_widget_seguro("geo_municipio", meta_car["municipio_uf"])

        glebas_atuais = list(st.session_state.get("glebas_kml") or [])
        # Se não houver glebas ainda (ou se a única gleba existente já era deste mesmo CAR), atualiza direto!
        apenas_mesmo_car = (
            len(glebas_atuais) > 0
            and all(cod_car_encontrado in str(g.get("arquivo_origem") or "") for g in glebas_atuais)
        )
        if (not glebas_atuais) or apenas_mesmo_car:
            st.session_state["glebas_kml"] = list(glebas_car)
            st.session_state.pop("_car_resultado_pendente", None)
            anexo_g = sincronizar_anexo_geo()
            with engine.begin() as conn:
                conn.execute(
                    text("""
                        UPDATE propostas
                        SET glebas_kml = CAST(:gl AS jsonb),
                            geo_anexo = CAST(:ga AS jsonb),
                            atualizado_em = NOW(),
                            atualizado_por = :u
                        WHERE id = :pid
                    """),
                    {
                        "gl": json.dumps(glebas_car, ensure_ascii=False),
                        "ga": json.dumps(anexo_g, ensure_ascii=False),
                        "u": usuario_atual,
                        "pid": pid,
                    },
                )
            anexado_auto = True
        else:
            # Já existem glebas customizadas (ex.: talhão de plantio) — deixa o resultado pronto para somar ou substituir
            st.session_state["_car_resultado_pendente"] = {
                "glebas": glebas_car,
                "meta": meta_car,
                "mensagem": msg_sicar,
            }

    resumo_car = {
        "numero_car": cod_car_encontrado,
        "ok_sicar": bool(ok_sicar and glebas_car),
        "anexado_auto": anexado_auto,
        "meta": meta_car or {},
        "qtd_poligonos": len(glebas_car or []),
        "mensagem": msg_sicar,
    }
    if st.session_state.get("proposta_id_edicao") == pid:
        st.session_state["_ultimo_car_auto_puxado"] = resumo_car

    registrar_auditoria(
        "CONSULTA_AUTO_CAR_GEO",
        f"Proposta #{pid} | CAR: {cod_car_encontrado} | SICAR: {'OK (' + str(len(glebas_car)) + ' polígono)' if ok_sicar else 'Pendente'}",
    )
    return resumo_car


def atualizar_analise_documento_db(doc_id, status_analise, analise_ia_dict=None, data_emissao=None, data_validade=None, observacao=None, novo_tipo_documento=None):
    """
    Atualiza status, parecer da IA, datas, observação e (quando reclassificado pela IA ou usuário)
    o tipo_documento e a categoria, sincronizando também o Checklist!
    """
    doc_cur = obter_documento_completo_db(doc_id)
    if not doc_cur:
        raise PermissionError("Documento não encontrado ou sem permissão de acesso.")

    pid = int(doc_cur["proposta_id"])
    st_norm = str(status_analise or doc_cur.get("status_analise") or "PENDENTE").strip().upper()
    if st_norm not in ("PENDENTE", "APROVADO", "ALERTA", "REPROVADO"):
        st_norm = "ALERTA"

    ia_final = dict(analise_ia_dict) if isinstance(analise_ia_dict, dict) else dict(doc_cur.get("analise_ia") or {})
    dt_e_final = data_emissao if data_emissao is not None else doc_cur.get("data_emissao")
    dt_v_final = data_validade if data_validade is not None else doc_cur.get("data_validade")
    obs_final = str(observacao).strip() if observacao is not None else str(doc_cur.get("observacao") or "")

    if dt_e_final is None and ia_final.get("data_emissao_detectada"):
        try:
            dt_e_final = datetime.strptime(str(ia_final["data_emissao_detectada"])[:10], "%Y-%m-%d").date()
        except ValueError:
            pass
    if dt_v_final is None and ia_final.get("data_validade_detectada"):
        try:
            dt_v_final = datetime.strptime(str(ia_final["data_validade_detectada"])[:10], "%Y-%m-%d").date()
        except ValueError:
            pass

    tipo_final = str(doc_cur.get("tipo_documento") or "Outro Documento Complementar")
    cat_final = str(doc_cur.get("categoria") or "OUTROS")

    # Se foi informado novo tipo ou se a IA sugeriu um tipo exato do catálogo quando estava genérico/divergente
    sugestao_ia = str(ia_final.get("tipo_catalogo_sugerido") or "").strip()
    if novo_tipo_documento and novo_tipo_documento in CATALOGO_DOCS_ANEXOS:
        tipo_final = novo_tipo_documento
        cat_final = CATALOGO_DOCS_ANEXOS[tipo_final].get("categoria") or cat_final
    elif sugestao_ia in CATALOGO_DOCS_ANEXOS and (
        tipo_final == "Outro Documento Complementar" or not ia_final.get("corresponde_tipo_selecionado", True)
    ):
        tipo_final = sugestao_ia
        cat_final = CATALOGO_DOCS_ANEXOS[tipo_final].get("categoria") or cat_final

    chk_k = (CATALOGO_DOCS_ANEXOS.get(tipo_final) or {}).get("checklist_key") or ""

    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE proposta_documentos
                SET categoria = :cat,
                    tipo_documento = :tipo,
                    status_analise = :st,
                    analise_ia = CAST(:ia AS jsonb),
                    data_emissao = :dt_e,
                    data_validade = :dt_v,
                    observacao = :obs
                WHERE id = :did
            """),
            {
                "cat": cat_final,
                "tipo": tipo_final,
                "st": st_norm,
                "ia": json.dumps(ia_final, ensure_ascii=False),
                "dt_e": dt_e_final,
                "dt_v": dt_v_final,
                "obs": obs_final,
                "did": int(doc_id),
            },
        )
        if chk_k:
            row_chk = conn.execute(
                text("SELECT COALESCE(checklist_docs, '{}'::jsonb) AS chk FROM propostas WHERE id = :pid"),
                {"pid": pid},
            ).mappings().first()
            chk_db = dict(row_chk["chk"] or {}) if row_chk else {}
            if not chk_db.get(chk_k):
                chk_db[chk_k] = True
                conn.execute(
                    text("UPDATE propostas SET checklist_docs = CAST(:chk AS jsonb) WHERE id = :pid"),
                    {"chk": json.dumps(chk_db, ensure_ascii=False), "pid": pid},
                )
                if st.session_state.get("proposta_id_edicao") == pid:
                    st.session_state.setdefault("checklist_docs", {})[chk_k] = True
                    st.session_state.setdefault("_pendentes_chk_widgets", []).append(chk_k)

    _listar_documentos_proposta_cached.clear()
    _obter_documento_bytes_cached.clear()

    if tipo_final == "CAR":
        cands_upd = []
        dados_ext_ia = ia_final.get("dados_extraidos") if isinstance(ia_final.get("dados_extraidos"), dict) else {}
        for v_ext in dados_ext_ia.values():
            if v_ext:
                cands_upd.append(str(v_ext))
        if doc_cur.get("conteudo_bytes"):
            cands_upd.append({
                "nome_arquivo": doc_cur.get("nome_arquivo") or "",
                "raw_bytes": doc_cur.get("conteudo_bytes"),
            })
        if cands_upd:
            processar_car_automatico_para_georreferenciamento(pid, cands_upd)


def excluir_documento_proposta_db(doc_id):
    """Remove um documento anexado à proposta (respeitando permissões e isolamento de unidade)."""
    if not tem_permissao("criar_editar_proposta"):
        raise PermissionError("Seu perfil não possui permissão para remover documentos.")
    doc_cur = obter_documento_completo_db(doc_id)
    if not doc_cur:
        raise PermissionError("Documento não encontrado ou pertencente a outra unidade.")
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM proposta_documentos WHERE id = :did"), {"did": int(doc_id)})
    _listar_documentos_proposta_cached.clear()
    _obter_documento_bytes_cached.clear()
    registrar_auditoria(
        "EXCLUIR_DOCUMENTO",
        f"Proposta #{doc_cur['proposta_id']} | {doc_cur['tipo_documento']} ({doc_cur['nome_arquivo']})",
    )


def salvar_analise_enquadramento_proposta_db(proposta_id, analise_dict):
    """Salva o parecer consolidado de enquadramento e conformidade bancária na proposta."""
    pid = int(proposta_id)
    if not _validar_acesso_proposta_unidade(pid):
        raise PermissionError("Acesso negado à proposta de outra unidade.")
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE propostas
                SET analise_enquadramento = CAST(:an AS jsonb),
                    atualizado_em = NOW(),
                    atualizado_por = :u
                WHERE id = :pid
            """),
            {"an": json.dumps(analise_dict, ensure_ascii=False, default=str), "u": usuario_atual, "pid": pid},
        )
    if st.session_state.get("proposta_id_edicao") == pid:
        st.session_state["analise_enquadramento"] = analise_dict


def gerar_zip_documentos_proposta(proposta_id, nome_cliente="PROPOSTA"):
    """Empacota todos os documentos anexados da proposta num arquivo .ZIP organizado por categoria."""
    docs_full = listar_documentos_proposta_db(proposta_id, incluir_bytes=True)
    buf = io.BytesIO()
    nomes_usados = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx_d, d_doc in enumerate(docs_full, start=1):
            cat = re.sub(r"[^A-Za-z0-9_-]+", "_", str(d_doc.get("categoria") or "OUTROS")).strip("_")
            tipo_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", str(d_doc.get("tipo_documento") or "DOC")).strip("_")[:45]
            arq_orig = re.sub(r"[^A-Za-z0-9._-]+", "_", str(d_doc.get("nome_arquivo") or f"arquivo_{idx_d}.pdf")).strip("_")
            caminho = f"{cat}/{idx_d:02d}_{tipo_slug}_{arq_orig}"
            while caminho in nomes_usados:
                caminho = f"{cat}/{idx_d:02d}_{d_doc['id']}_{arq_orig}"
            nomes_usados.add(caminho)
            zf.writestr(caminho, d_doc["conteudo_bytes"])
    return buf.getvalue()


def obter_todos_bancos_proposta(d_proposta):
    """
    Retorna lista unificada de todos os bancos de envio da proposta:
    1º) Banco Principal (`banco_destino` + `banco_municipio`);
    2º) Bancos Adicionais (`bancos_adicionais`), evitando duplicatas exatas.
    """
    d = d_proposta or {}
    lista = []
    vistos = set()

    b_prin = str(d.get("banco_destino") or "").strip()
    m_prin = str(d.get("banco_municipio") or "").strip()
    if b_prin:
        chave_p = (b_prin.upper(), m_prin.upper())
        vistos.add(chave_p)
        lista.append({
            "banco": b_prin,
            "municipio": m_prin,
            "principal": True,
            "status": "PRINCIPAL",
            "parecer": str(d.get("parecer_agencia") or "").strip(),
        })

    for b_add in (d.get("bancos_adicionais") or []):
        if not isinstance(b_add, dict):
            continue
        nm_b = str(b_add.get("banco") or "").strip()
        mn_b = str(b_add.get("municipio") or "").strip()
        if not nm_b:
            continue
        chave_a = (nm_b.upper(), mn_b.upper())
        if chave_a in vistos:
            continue
        vistos.add(chave_a)
        lista.append({
            "banco": nm_b,
            "municipio": mn_b,
            "principal": False,
            "status": str(b_add.get("status") or "AGUARDANDO ENVIO").strip(),
            "parecer": str(b_add.get("parecer") or "").strip(),
        })
    return lista


def resolver_pacote_para_banco(nome_banco):
    """Mapeia o nome do banco/cooperativa para a chave correspondente em PACOTES_BANCOS."""
    b_up = str(nome_banco or "").strip().upper()
    if not b_up:
        return "PACOTE CLIENTE (SEM BANCO)"
    for pk in PACOTES_BANCOS.keys():
        if pk != "PACOTE CLIENTE (SEM BANCO)" and (b_up == pk or b_up.startswith(pk)):
            return pk
    if "BRASIL" in b_up or b_up == "BB":
        return "BANCO DO BRASIL"
    if "SICOOB" in b_up:
        return "SICOOB"
    if "CRESOL" in b_up:
        return "CRESOL"
    if "CAIXA" in b_up or "CEF" in b_up:
        return "CAIXA"
    if "BRADESCO" in b_up:
        return "BRADESCO"
    return "PACOTE CLIENTE (SEM BANCO)"


def montar_docs_do_pacote_banco(d_banco, pacote_nome, incluir_abas_cliente, incluir_aval=True, incluir_geo_no_pacote=False):
    """Monta a lista exata de folhas A4 do pacote de uma instituição financeira."""
    docs_do_pacote = list(incluir_abas_cliente or []) + list(PACOTES_BANCOS.get(pacote_nome, []))
    if pacote_nome == "BANCO DO BRASIL" and incluir_aval:
        if d_banco.get("avalista_nome"):
            docs_do_pacote.extend(["BB AVAL", "SICOR AVAL"])
        if d_banco.get("conjuge_avalista_nome"):
            docs_do_pacote.extend(["BB CONJUGE AVAL", "SICOR CONJUGE AVAL"])
    if incluir_geo_no_pacote and d_banco.get("glebas_kml"):
        docs_do_pacote.append("CROQUI GEORREFERENCIADO")
    return docs_do_pacote


def gerar_zip_pacotes_multibanco(d_pdf, todos_bancos, incluir_abas_cliente, incluir_aval=True, incluir_geo_no_pacote=False, usar_data_atual=True):
    """
    Gera 1 arquivo .ZIP contendo 1 pacote PDF completo e individualizado para cada banco
    da proposta (com Carta-Proposta endereçada apenas àquele banco + formulários exclusivos dele).
    """
    nome_base = re.sub(r"[^A-Za-z0-9_-]+", "_", d_pdf.get("cliente_nome") or "PROPOSTA").strip("_") or "PROPOSTA"
    buf = io.BytesIO()
    nomes_usados = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx_b, b_info in enumerate(todos_bancos, start=1):
            nm_b = str(b_info.get("banco") or "").strip()
            mn_b = str(b_info.get("municipio") or "").strip()
            if not nm_b:
                continue
            d_b = dict(d_pdf)
            d_b["banco_destino"] = nm_b
            d_b["banco_municipio"] = mn_b or d_pdf.get("banco_municipio", "")
            pacote_b = resolver_pacote_para_banco(nm_b)
            docs_b = montar_docs_do_pacote_banco(
                d_b,
                pacote_b,
                incluir_abas_cliente,
                incluir_aval=incluir_aval,
                incluir_geo_no_pacote=incluir_geo_no_pacote,
            )
            if not docs_b:
                continue
            pdf_b = gerar_pdf_bytes(d_b, docs_b, empresa_cfg=EMPRESA_ATUAL, taxa_cheia_cfg=TAXA_CHEIA_ATUAL, usar_data_atual=usar_data_atual)
            slug_b = re.sub(r"[^A-Za-z0-9_-]+", "_", nm_b).strip("_")[:40] or f"BANCO_{idx_b}"
            arq_nome = f"{idx_b:02d}_PACOTE_{slug_b}_{nome_base}.pdf"
            while arq_nome in nomes_usados:
                arq_nome = f"{idx_b:02d}_{len(nomes_usados)}_PACOTE_{slug_b}_{nome_base}.pdf"
            nomes_usados.add(arq_nome)
            zf.writestr(arq_nome, pdf_b)
    return buf.getvalue()


INTERVALO_AUTOSAVE_SEG = 30


def executar_salvamento_automatico(origem="edicao", forcar_agora=False):
    """
    MECANISMO DE SALVAMENTO AUTOMÁTICO PERIÓDICO (A CADA 30 SEGUNDOS):
    - Durante a digitação (origem='edicao' com forcar_agora=False): NÃO acessa o banco
      de dados (zero travamento ao digitar!). Apenas sinaliza alteração pendente em memória.
    - A cada 30 segundos (origem='timer_30s') ou ao trocar de aba principal (origem='troca_aba'):
      se houver alteração real desde o último salvamento, grava no banco em 1 única transação.
    """
    sincronizar_widgets_para_estado()

    if not st.session_state.get("auto_save_ativo", True):
        st.session_state["_autosave_pendente"] = False
        return None
    if not tem_permissao("criar_editar_proposta"):
        return None

    d_atual = montar_dicionario_proposta()
    if not d_atual["cliente_nome"]:
        st.session_state["_autosave_pendente"] = False
        return None
    ok_cpf, _, _ = validar_cpf_cnpj(d_atual["cliente_cpf"], permitir_vazio=False)
    ok_tel, _, _ = validar_telefone_br(d_atual["cliente_telefone"], permitir_vazio=True)
    ok_av, _, _ = validar_cpf_cnpj(d_atual["avalista_cpf"], permitir_vazio=True)
    ok_cj, _, _ = validar_cpf_cnpj(d_atual["conjuge_avalista_cpf"], permitir_vazio=True, somente_cpf=True)
    if not (ok_cpf and ok_tel and ok_av and ok_cj):
        st.session_state["_autosave_pendente"] = False
        return None

    hash_atual = _calcular_hash_proposta(d_atual)
    if hash_atual == st.session_state.get("_ultimo_hash_salvo"):
        st.session_state["_autosave_pendente"] = False
        return None

    # Durante digitação comum, apenas marca pendência na memória (0 ms) e aguarda o ciclo de 30s
    if not forcar_agora and origem == "edicao":
        st.session_state["_autosave_pendente"] = True
        return None

    try:
        pid = salvar_tudo_no_banco(silencioso=True)
        if pid:
            hora_agora = datetime.now(FUSO_BRASILIA).strftime("%H:%M:%S")
            msg = f"💾 Proposta #{pid} salva automaticamente às {hora_agora}"
            st.session_state["_toast_autosave"] = msg
            st.session_state["_ultimo_autosave_txt"] = f"Salvo automaticamente às {hora_agora} (Proposta #{pid})"
            st.session_state["_autosave_pendente"] = False
            st.session_state["_ultimo_autosave_ts"] = time.time()
            return pid
    except Exception as exc:
        st.session_state["_toast_autosave"] = f"⚠️ Aviso no salvamento automático: {exc}"
    return None


def cb_trocar_aba():
    """Salva imediatamente qualquer alteração pendente ao trocar de página principal."""
    executar_salvamento_automatico(origem="troca_aba", forcar_agora=True)


def _solicitar_rolagem_topo():
    """Agenda rolagem garantida ao topo da tela com identificador único (nunca ignorado pelo navegador)."""
    st.session_state["_rolar_para_topo"] = True
    st.session_state["_scroll_nonce"] = int(st.session_state.get("_scroll_nonce", 0)) + 1


def cb_ir_para_aba(nova_aba):
    """Troca de página disparando o salvamento automático e rolando a nova página para o alto da tela."""
    if nova_aba == st.session_state.get("_nav_aba"):
        _solicitar_rolagem_topo()
        return
    cb_trocar_aba()
    st.session_state["_nav_aba"] = nova_aba
    _solicitar_rolagem_topo()


def cb_ir_para_aba_via_widget(chave_widget):
    """Callback usado pelos menus compactos mobile (topo e barra lateral)."""
    nova_aba = st.session_state.get(chave_widget)
    if nova_aba:
        cb_ir_para_aba(nova_aba)


def cb_a4_selecionar_preview(alvo):
    """Ativa automaticamente a visualização na tela assim que o usuário escolhe um pacote/documento na Aba 4."""
    st.session_state["_aba4_preview_alvo"] = alvo


def cb_alternar_doc_aberto(doc_id):
    """Abre (ou fecha, se já aberto) a visualização automática ao clicar diretamente no arquivo anexado."""
    st.session_state["_subaba_a1"] = "docs"
    if st.session_state.get("_doc_aberto_id") == doc_id:
        st.session_state["_doc_aberto_id"] = None
    else:
        st.session_state["_doc_aberto_id"] = doc_id


def cb_registrar_impressao_envio_db(proposta_id, usar_data_hoje=True):
    """
    Registra a data/hora do dia atual em `ultima_impressao_envio` (e `data_envio_docs`)
    ao baixar/enviar os PDFs, preservando intacta a data inicial da inclusão (`data_proposta` e `criado_em`).
    """
    if not proposta_id or not usar_data_hoje:
        return
    try:
        pid = int(proposta_id)
        if not _validar_acesso_proposta_unidade(pid):
            return
        hoje_br_str = hoje_brasilia().strftime("%d/%m/%Y")
        with engine.begin() as conn:
            conn.execute(
                text("""
                    UPDATE propostas
                    SET ultima_impressao_envio = NOW(),
                        data_envio_docs = :dt_env
                    WHERE id = :pid
                """),
                {"dt_env": hoje_br_str, "pid": pid},
            )
        if st.session_state.get("proposta_id_edicao") == pid:
            st.session_state["data_envio_docs"] = hoje_br_str
            st.session_state["_w_data_envio_docs"] = hoje_br_str
            st.session_state["proposta_ultima_impressao_envio"] = datetime.now(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M")
    except Exception:
        pass


def renderizar_rodape_navegacao(aba_anterior=None, rotulo_ant="", aba_proxima=None, rotulo_prox=""):
    """Exibe botões práticos de Voltar / Próxima Etapa no final da página (sem precisar rolar para cima)."""
    st.divider()
    c_ant, c_meio, c_prox = st.columns([1.4, 1.2, 1.4])
    if aba_anterior:
        c_ant.button(
            f"⬅️ {rotulo_ant}",
            key=f"btn_rodape_ant_{aba_anterior[:12]}",
            on_click=cb_ir_para_aba,
            args=(aba_anterior,),
            use_container_width=True,
        )
    if aba_proxima:
        c_prox.button(
            f"{rotulo_prox} ➡️",
            key=f"btn_rodape_prox_{aba_proxima[:12]}",
            on_click=cb_ir_para_aba,
            args=(aba_proxima,),
            type="primary",
            use_container_width=True,
        )


# ============================================================================
# 7. INICIALIZAÇÃO, BARRA LATERAL E BARRA DE ABAS REATIVA
# ============================================================================
inicializar_estado_proposta()
catalogo_servicos, listas_cat, df_contabilidades = carregar_listas_auxiliares()

# Exibe notificação discreta quando o salvamento automático acabou de acontecer
if st.session_state.get("_toast_autosave"):
    st.toast(st.session_state["_toast_autosave"])
    st.session_state["_toast_autosave"] = ""

ABAS_DEFINICAO = [
    ("📋 1. Nova Proposta & Cliente", "📋 1. Proposta", "Dados do cliente, propriedade, crédito, checklist e avalistas"),
    ("🌱 2. Análise Produtiva", "🌱 2. Produção", "Propriedades, produção agrícola, semoventes, rendas e bens"),
    ("🧾 3. Ordem de Serviço & LGPD", "🧾 3. OS & LGPD", "Honorários, descontos, forma de pagamento e conferência LGPD"),
    ("🖨️ 4. Imprimir / PDFs (P&B)", "🖨️ 4. PDFs", "Pacotes bancários, documentos individuais e checklist em PDF"),
    ("🗂️ 5. Histórico & Cadastros", "🗂️ 5. Histórico", "Histórico de propostas salvas, Excel e cadastro de contabilidades"),
]
eh_admin_painel = tem_permissao("gerenciar_usuarios")
eh_master_painel = eh_admin_master(usuario_atual)
if eh_admin_painel:
    ABAS_DEFINICAO.append(
        ("🔐 6. Administração (Usuários)", "🔐 6. Usuários", "Gerenciar usuários ativos, senhas e tipos de autorizações")
    )
if eh_master_painel:
    ABAS_DEFINICAO.append(
        ("⚙️ 7. Configurações do Sistema", "⚙️ 7. Sistema", "EXCLUSIVO ADMIN MASTER: configurações globais, empresa, honorários, listas e auditoria")
    )

titulos_abas = [a[0] for a in ABAS_DEFINICAO]
if "_nav_aba" not in st.session_state or st.session_state["_nav_aba"] not in titulos_abas:
    st.session_state["_nav_aba"] = titulos_abas[0]

aba_ativa = st.session_state["_nav_aba"]

with st.sidebar:
    st.markdown(f"### 🌱 {EMPRESA_ATUAL['nome_fantasia']}")
    # Atalho de navegação rápida exibido na barra lateral apenas em telas mobile/Android (<= 900px)
    if st.session_state.get("nav_sidebar_mobile") != aba_ativa:
        st.session_state["nav_sidebar_mobile"] = aba_ativa
    st.selectbox(
        "🧭 Ir para Etapa:",
        options=titulos_abas,
        key="nav_sidebar_mobile",
        on_change=cb_ir_para_aba_via_widget,
        args=("nav_sidebar_mobile",),
    )
    nome_exib_user = st.session_state.get("usuario_nome") or usuario_atual
    perfil_exib_user = st.session_state.get("usuario_perfil", "ATENDENTE")
    eh_master_atual = eh_admin_master(usuario_atual)
    st.caption(f"👤 **{nome_exib_user}** ({usuario_atual})")
    sede_exib_user = unidade_usuario_logado()
    rot_sede_exib = (SEDES_REGULARIZE.get(sede_exib_user) or {}).get("rotulo", sede_exib_user)
    if eh_master_atual:
        st.caption("👑 Perfil: **ADMIN MASTER**")
        st.caption("🌐 Acesso: **Todas as Unidades**")
    elif pode_acessar_todas_unidades():
        st.caption(f"🛡️ Perfil: **{perfil_exib_user}**")
        st.caption("🌐 Acesso: **Todas as Unidades**")
    else:
        st.caption(f"🛡️ Perfil: **{perfil_exib_user}**")
        st.caption(f"🏢 Unidade: **{rot_sede_exib}**")

    if st.session_state.get("proposta_id_edicao"):
        dt_inc_sb = st.session_state.get("data_proposta")
        dt_inc_sb_txt = dt_inc_sb.strftime("%d/%m/%Y") if isinstance(dt_inc_sb, (date, datetime)) else str(dt_inc_sb or "")
        ult_em_sb = st.session_state.get("proposta_atualizado_em") or ""
        ult_por_sb = st.session_state.get("proposta_atualizado_por") or ""
        ult_env_sb = st.session_state.get("proposta_ultima_impressao_envio") or ""
        detalhe_sb = f"\n\n📅 Inclusão inicial: **{dt_inc_sb_txt}**" if dt_inc_sb_txt else ""
        if ult_env_sb:
            detalhe_sb += f"\n\n🖨️ Últ. impressão/envio: **{ult_env_sb}**"
        if ult_em_sb:
            detalhe_sb += f"\n\n🕒 Última atualização: **{ult_em_sb}**"
        if ult_por_sb:
            detalhe_sb += f"\n\n👤 Por: `{ult_por_sb}`"
        st.info(f"✏️ Editando Proposta **#{st.session_state['proposta_id_edicao']}**{detalhe_sb}")
    else:
        st.success("🆕 Nova Proposta")

    st.button("🆕 Limpar / Nova Proposta", on_click=cb_limpar_formulario, use_container_width=True)

    if tem_permissao("criar_editar_proposta"):
        if st.button("💾 Salvar Proposta Agora", type="primary", use_container_width=True):
            pid = salvar_tudo_no_banco(silencioso=False)
            if pid:
                st.success(f"✅ Proposta #{pid} salva com sucesso!")

        st.toggle(
            "🔄 Salvamento automático (a cada 30s)",
            key="auto_save_ativo",
            help="Salva automaticamente no banco de dados a cada 30 segundos se houver alterações (sem travar enquanto você digita) e também ao trocar de aba.",
        )

        _deco_frag_30s = (
            st.fragment(run_every=INTERVALO_AUTOSAVE_SEG)
            if hasattr(st, "fragment")
            else (lambda fn: fn)
        )

        @_deco_frag_30s
        def _monitor_autosave_30s():
            if not st.session_state.get("auto_save_ativo", True):
                st.caption("⏸️ Salvamento automático pausado.")
                return

            agora_ts = time.time()
            ult_ts = float(st.session_state.get("_ultimo_autosave_ts") or 0.0)
            # Quando rodado via fragment(run_every=30) ou após >= 30s no fallback, executa o salvamento
            if hasattr(st, "fragment") or (agora_ts - ult_ts >= INTERVALO_AUTOSAVE_SEG):
                pid_auto = executar_salvamento_automatico(origem="timer_30s", forcar_agora=True)
                if pid_auto and st.session_state.get("_toast_autosave"):
                    st.toast(st.session_state["_toast_autosave"])
                    st.session_state["_toast_autosave"] = ""

            if st.session_state.get("_autosave_pendente"):
                st.caption("⏳ Alterações pendentes (salva em até 30s)...")
            elif st.session_state.get("_ultimo_autosave_txt"):
                st.caption(f"🕒 {st.session_state['_ultimo_autosave_txt']}")
            else:
                st.caption("🕒 Salvamento automático a cada 30s (preencha Nome + CPF/CNPJ).")

        _monitor_autosave_30s()
    else:
        st.warning("🔒 Modo Somente Consulta")

    st.divider()
    with st.expander("✏️ Alterar Meu Nome"):
        with st.form("form_alterar_proprio_nome"):
            novo_nome_prop = st.text_input(
                "Nome de exibição *",
                value=nome_exib_user,
                max_chars=120,
                placeholder="Ex.: Maria Silva",
                help="Este nome aparece na barra lateral, no Histórico (Criado por / Atualizado por) e na lista da equipe.",
            )
            if st.form_submit_button("💾 Atualizar Nome", use_container_width=True):
                nome_limpo = normalizar_espacos(novo_nome_prop)
                nome_anterior = str(st.session_state.get("usuario_nome") or "").strip()
                if len(nome_limpo) < 2:
                    st.error("❌ Informe um nome válido com pelo menos 2 caracteres.")
                elif nome_limpo == nome_anterior:
                    st.info("O nome digitado já é o seu nome atual.")
                else:
                    with engine.begin() as conn:
                        conn.execute(
                            text("""
                                UPDATE usuarios_sistema
                                SET nome = :n, atualizado_em = NOW()
                                WHERE LOWER(email) = :e
                            """),
                            {"n": nome_limpo, "e": usuario_atual.lower()},
                        )
                    st.session_state["usuario_nome"] = nome_limpo
                    if usuario_atual.lower() in str(st.session_state.get("proposta_atualizado_por") or "").lower():
                        st.session_state["proposta_atualizado_por"] = fmt_usuario_historico(usuario_atual, nome_limpo)
                    limpar_cache_form_admin_usuario(usuario_atual)
                    registrar_auditoria(
                        "ALTERAR_PROPRIO_NOME",
                        f"{usuario_atual}: '{nome_anterior}' -> '{nome_limpo}'",
                    )
                    st.session_state["_toast_autosave"] = f"✅ Nome atualizado para '{nome_limpo}'!"
                    st.rerun()

    with st.expander("🔑 Alterar Minha Senha"):
        with st.form("form_alterar_propria_senha", clear_on_submit=True):
            s_atual = st.text_input("Senha atual *", type="password")
            s_nova = st.text_input("Nova senha (mín. 4 caract.) *", type="password")
            s_conf = st.text_input("Confirmar nova senha *", type="password")
            if st.form_submit_button("💾 Atualizar Senha", use_container_width=True):
                u_prop = carregar_usuario_db(usuario_atual)
                if not u_prop or not verificar_senha_hash(s_atual, u_prop["senha_hash"]):
                    st.error("❌ Senha atual incorreta.")
                elif len(s_nova) < 4:
                    st.error("❌ A nova senha deve ter pelo menos 4 caracteres.")
                elif s_nova != s_conf:
                    st.error("❌ A confirmação da nova senha não confere.")
                elif s_nova == s_atual:
                    st.warning("Informe uma senha diferente da atual.")
                else:
                    with engine.begin() as conn:
                        conn.execute(
                            text("""
                                UPDATE usuarios_sistema
                                SET senha_hash = :sh, atualizado_em = NOW()
                                WHERE LOWER(email) = :e
                            """),
                            {"sh": gerar_hash_senha(s_nova), "e": usuario_atual.lower()},
                        )
                        registrar_senha_no_cofre(
                            conn,
                            usuario_atual,
                            u_prop["nome"],
                            s_nova,
                            usuario_atual,
                            origem="Alterada pelo próprio usuário",
                        )
                    registrar_auditoria("ALTERAR_PROPRIA_SENHA", f"{usuario_atual} alterou a própria senha")
                    st.success("✅ Senha atualizada com sucesso!")

    if st.button("🚪 Sair do Sistema", use_container_width=True):
        st.session_state.clear()
        st.rerun()


# ============================================================================
# 8. NAVEGAÇÃO PRINCIPAL RESPONSIVA (DESKTOP: BARRA FIXA | ANDROID: MENU COMPACTO)
# ============================================================================
# Âncora invisível no topo absoluto da página para a rolagem automática voltar ao início
st.markdown('<div id="regularize-topo-pagina" style="height:1px; margin:0; padding:0;"></div>', unsafe_allow_html=True)

# 8A. Menu compacto de 1 linha para Android / Celular (visível apenas em telas <= 900px via CSS)
if st.session_state.get("nav_mobile_select") != aba_ativa:
    st.session_state["nav_mobile_select"] = aba_ativa
st.selectbox(
    "Navegação do Sistema",
    options=titulos_abas,
    format_func=lambda x: f"☰  {x}",
    key="nav_mobile_select",
    on_change=cb_ir_para_aba_via_widget,
    args=("nav_mobile_select",),
    label_visibility="collapsed",
)

# 8B. Barra superior congelada para Desktop (visível apenas em telas >= 901px via CSS)
cols_nav = st.columns(len(ABAS_DEFINICAO), gap="small")
for idx_aba, (id_aba, rotulo_curto, dica_aba) in enumerate(ABAS_DEFINICAO):
    eh_atual = (aba_ativa == id_aba)
    cols_nav[idx_aba].button(
        rotulo_curto,
        key=f"btn_nav_{idx_aba}",
        type="primary" if eh_atual else "secondary",
        help=dica_aba,
        on_click=cb_ir_para_aba,
        args=(id_aba,),
        use_container_width=True,
    )

# Avisos globais gerenciados pelo Admin Master na Aba 7
if SISTEMA_ATUAL.get("modo_manutencao") and eh_master_painel:
    st.warning("🛠️ **MODO MANUTENÇÃO ATIVADO:** Somente o Admin Master está com acesso liberado no momento. Desative em **⚙️ 7. Sistema** quando concluir.")
if str(SISTEMA_ATUAL.get("aviso_equipe") or "").strip():
    st.info(f"📢 **Aviso da Administração:** {SISTEMA_ATUAL['aviso_equipe']}")


# ----------------------------------------------------------------------------
# ABA 1: NOVA PROPOSTA & CADASTRO DO CLIENTE
# ----------------------------------------------------------------------------
if aba_ativa == "📋 1. Nova Proposta & Cliente":
    _pid_a1_cnt = st.session_state.get("proposta_id_edicao")
    _qtd_docs_a1 = len(listar_documentos_proposta_db(_pid_a1_cnt, incluir_bytes=False)) if _pid_a1_cnt else 0
    _rot_tab_docs = f"📎 Documentos Anexados & Análise ({_qtd_docs_a1})" if _qtd_docs_a1 else "📎 Documentos Anexados & Análise (Crédito Rural / Bancos)"

    if st.session_state.get("_subaba_a1") not in ("dados", "docs"):
        st.session_state["_subaba_a1"] = "dados"
    subaba_a1_atual = st.session_state["_subaba_a1"]

    col_sub_d, col_sub_a = st.columns(2, gap="small")
    col_sub_d.button(
        "📝 Dados da Proposta & Cliente",
        key="btn_subaba_a1_dados",
        type="primary" if subaba_a1_atual == "dados" else "secondary",
        on_click=cb_ir_subaba_a1,
        args=("dados",),
        use_container_width=True,
    )
    col_sub_a.button(
        _rot_tab_docs,
        key="btn_subaba_a1_docs",
        type="primary" if subaba_a1_atual == "docs" else "secondary",
        on_click=cb_ir_subaba_a1,
        args=("docs",),
        use_container_width=True,
    )
    st.markdown("<hr style='margin: 6px 0 12px 0; border: none; border-top: 1px solid #CBD5E1;'>", unsafe_allow_html=True)

    if subaba_a1_atual == "dados":
        # Aplica atualizações agendadas (ex.: Nº do CAR e Município puxados dos Documentos) ANTES de criar widgets
        for _campo_pend, _val_pend in st.session_state.pop("_pendentes_campos_widgets", {}).items():
            st.session_state[_campo_pend] = _val_pend
            st.session_state[f"_w_{_campo_pend}"] = _val_pend

        st.subheader("🔍 Pesquisar Cliente Cadastrado")
        termo_cli = st.text_input(
            "Digite parte do Nome ou CPF/CNPJ para carregar dados e imóveis salvos:",
            placeholder="",
        )
        if termo_cli.strip():
            ver_todas_pesq = pode_acessar_todas_unidades()
            sede_u_pesq = unidade_usuario_logado()
            with engine.connect() as conn:
                df_encontrados = pd.read_sql(
                    text("""
                        SELECT c.cpf_cnpj, c.nome, COALESCE(c.cidade, '') AS cidade,
                               COALESCE(NULLIF(c.sede_unidade, ''), 'MATRIZ — DIVINO (MG)') AS sede_unidade
                        FROM clientes c
                        WHERE (UPPER(c.nome) LIKE :t OR c.cpf_cnpj LIKE :t_num)
                          AND (
                              :ver_todas = TRUE
                              OR COALESCE(NULLIF(c.sede_unidade, ''), 'MATRIZ — DIVINO (MG)') = :sede_u
                              OR EXISTS (
                                  SELECT 1 FROM propostas p
                                  WHERE p.cliente_cpf_cnpj = c.cpf_cnpj
                                    AND COALESCE(NULLIF(p.sede_regularize, ''), 'MATRIZ — DIVINO (MG)') = :sede_u
                              )
                          )
                        ORDER BY c.nome LIMIT 20
                    """),
                    conn,
                    params={
                        "t": f"%{termo_cli.strip().upper()}%",
                        "t_num": f"%{apenas_digitos(termo_cli) or termo_cli.strip()}%",
                        "ver_todas": ver_todas_pesq,
                        "sede_u": sede_u_pesq,
                    },
                )
            if not df_encontrados.empty:
                opcoes_cli = {
                    f"{r['nome']} | {fmt_doc(r['cpf_cnpj'])} {('(' + r['cidade'] + ')') if r['cidade'] else ''}".strip(): r["cpf_cnpj"]
                    for _, r in df_encontrados.iterrows()
                }
                chaves_cli_ord = ordenar_alfabetico_ptbr(list(opcoes_cli.keys()))
                escolhido = st.selectbox("Selecione o cliente encontrado:", chaves_cli_ord)
                st.button(
                    "📥 Carregar Cadastro e Proposta deste Cliente",
                    on_click=cb_carregar_cliente,
                    args=(opcoes_cli[escolhido],),
                )
            else:
                st.caption("Nenhum cliente encontrado com esse termo. Preencha os campos abaixo para cadastrar.")

        st.divider()
        st.subheader("📄 Dados da Proposta e do Produtor")

        acesso_todas_sedes = pode_acessar_todas_unidades()
        if acesso_todas_sedes:
            opcoes_sedes = list(SEDES_REGULARIZE.keys())
        else:
            sede_fixa_u = unidade_usuario_logado()
            opcoes_sedes = [sede_fixa_u]
            if st.session_state.get("sede_regularize") != sede_fixa_u:
                definir_campo("sede_regularize", sede_fixa_u)

        c0, c1, c2, c3 = st.columns([1.45, 1.05, 0.95, 1.55])
        c0.selectbox(
            "🏢 Sede Regularize",
            options=opcoes_sedes,
            format_func=lambda k: SEDES_REGULARIZE[k]["rotulo"],
            key=preparar_widget_lista("sede_regularize", opcoes_sedes),
            on_change=cb_ao_trocar_sede,
            disabled=not acesso_todas_sedes,
            help=(
                "Escolha a Sede responsável pelo atendimento. A Matriz (Divino) mantém seus dados originais; Poços de Caldas e Varginha listam os municípios no raio de 100 km e suas instituições financeiras."
                if acesso_todas_sedes
                else "🔒 Seu usuário está vinculado exclusivamente a esta unidade. Somente Administradores e Supervisores podem alternar ou acessar dados das demais unidades."
            ),
        )
        c1.text_input("Local de Emissão", key=preparar_widget("local_emissao"), on_change=cb_sync_campo, args=("local_emissao",))
        c2.date_input(
            "Data Inicial (Inclusão)",
            key=preparar_widget("data_proposta"),
            format="DD/MM/YYYY",
            on_change=cb_sync_campo,
            args=("data_proposta",),
            help="Data inicial em que os dados da proposta foram incluídos (preservada no histórico). Na impressão/envio dos PDFs, sai automaticamente a data do dia atual.",
        )
        c3.text_input("Parceiro / Escritório", key=preparar_widget("parceiro"), on_change=cb_sync_campo, args=("parceiro",))

        sede_ativa = st.session_state.get("sede_regularize") or "MATRIZ — DIVINO (MG)"
        eh_sede_matriz, raio_sede_km, muns_sede_base, insts_sede_cidade, mapa_insts_sede = obter_municipios_e_instituicoes_da_sede(
            sede_ativa,
            st.session_state.get("banco_municipio", ""),
            listas_cat,
        )

        if eh_sede_matriz:
            # MATRIZ — DIVINO (MG): mantém 100% intactos os dados, municípios (150 km) e bancos da Matriz!
            b1, b2 = st.columns([1.4, 2.6])
            bancos_raw = list(insts_sede_cidade)
            if st.session_state["banco_destino"]:
                bancos_raw.append(st.session_state["banco_destino"])
            bancos_lista = [""] + ordenar_alfabetico_ptbr(bancos_raw)
            b1.selectbox(
                "Banco / Cooperativa de Destino",
                bancos_lista,
                key=preparar_widget_lista("banco_destino", bancos_lista),
                on_change=cb_sync_campo,
                args=("banco_destino",),
            )

            muns_raw = list(muns_sede_base)
            if st.session_state["banco_municipio"] and st.session_state["banco_municipio"] != "OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)":
                muns_raw.append(st.session_state["banco_municipio"])
            opcoes_mun_banco = [""] + ordenar_alfabetico_ptbr(muns_raw) + ["OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)"]
            b2.selectbox(
                "Município do Banco / Cooperativa (Matriz — raio de 150 km de Divino - MG)",
                opcoes_mun_banco,
                key=preparar_widget_lista("banco_municipio", opcoes_mun_banco),
                on_change=cb_sync_campo,
                args=("banco_municipio",),
                help="Digite o nome da cidade para buscar rapidamente entre os 182 municípios de MG, ES e RJ num raio de 150 km de Divino - MG.",
            )
            if st.session_state["banco_municipio"] == "OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)":
                b2.text_input(
                    "Digite o Município e UF do Banco / Cooperativa:",
                    key=preparar_widget("banco_municipio_custom"),
                    on_change=cb_sync_campo,
                    args=("banco_municipio_custom",),
                    placeholder="Ex.: Juiz de Fora - MG",
                )
        else:
            # POÇOS DE CALDAS (MG) ou VARGINHA (MG):
            # 1º seleciona o Município no raio de 100 km -> 2º lista automaticamente as Instituições Financeiras presentes nele!
            nome_sede_curto = SEDES_REGULARIZE[sede_ativa]["cidade_padrao"]
            b_mun, b_inst = st.columns([1.9, 2.1])

            muns_raw = list(muns_sede_base)
            if st.session_state["banco_municipio"] and st.session_state["banco_municipio"] != "OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)":
                muns_raw.append(st.session_state["banco_municipio"])
            opcoes_mun_banco = [""] + ordenar_alfabetico_ptbr(muns_raw) + ["OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)"]
            b_mun.selectbox(
                f"Município do Banco / Cooperativa (raio de {raio_sede_km} km de {nome_sede_curto} - MG)",
                opcoes_mun_banco,
                key=preparar_widget_lista("banco_municipio", opcoes_mun_banco),
                on_change=cb_ao_trocar_municipio_banco,
                help=f"Selecione a cidade ({len(muns_sede_base)} municípios no raio de {raio_sede_km} km de {nome_sede_curto} - MG) para carregar automaticamente as instituições financeiras presentes nela.",
            )
            if st.session_state["banco_municipio"] == "OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)":
                b_mun.text_input(
                    "Digite o Município e UF do Banco / Cooperativa:",
                    key=preparar_widget("banco_municipio_custom"),
                    on_change=cb_sync_campo,
                    args=("banco_municipio_custom",),
                    placeholder=f"Ex.: {nome_sede_curto} - MG",
                )

            mun_sel_atual = st.session_state.get("banco_municipio", "")
            bancos_raw = list(insts_sede_cidade)
            if st.session_state["banco_destino"] and st.session_state["banco_destino"] != "OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)":
                bancos_raw.append(st.session_state["banco_destino"])
            bancos_lista = [""] + ordenar_alfabetico_ptbr(bancos_raw) + ["OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)"]
            rotulo_inst = (
                f"Instituição Financeira em {mun_sel_atual} ({len(mapa_insts_sede[mun_sel_atual])} opções)"
                if mun_sel_atual in mapa_insts_sede
                else f"Instituição Financeira / Cooperativa (região de {nome_sede_curto})"
            )
            b_inst.selectbox(
                rotulo_inst,
                bancos_lista,
                key=preparar_widget_lista("banco_destino", bancos_lista),
                on_change=cb_sync_campo,
                args=("banco_destino",),
            )
            if st.session_state["banco_destino"] == "OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)":
                b_inst.text_input(
                    "Digite o nome da Instituição Financeira / Cooperativa:",
                    key=preparar_widget("banco_destino_custom"),
                    on_change=cb_sync_campo,
                    args=("banco_destino_custom",),
                    placeholder="Ex.: BANCO DO NORDESTE / BDMG",
                )
            if mun_sel_atual in mapa_insts_sede:
                st.caption(f"🏦 **Instituições presentes em {mun_sel_atual}:** " + " • ".join(mapa_insts_sede[mun_sel_atual]))

        # ====================================================================
        # ENVIO MULTIBANCO (1 PROPOSTA -> VÁRIOS BANCOS SEM DUPLICAR CADASTRO)
        # ====================================================================
        bancos_extras = list(st.session_state.get("bancos_adicionais") or [])
        rot_exp_mb = (
            f"🏦 Enviar esta Proposta para Mais Bancos (Multibanco) — +{len(bancos_extras)} banco(s) adicional(is)"
            if bancos_extras
            else "🏦 Enviar esta Proposta para Mais Bancos (Multibanco) — Opcional"
        )
        with st.expander(rot_exp_mb, expanded=bool(bancos_extras)):
            st.caption(
                "Mantenha **1 única proposta** (mesmo cliente, mesma produção, mesmos documentos e 1 única Ordem de Serviço) "
                "e adicione abaixo outros bancos/cooperativas onde ela também será protocolada. Na **Aba 4 (PDFs)** você "
                "imprime o pacote individual de cada banco (ou todos juntos em `.ZIP`) sem misturar nomes entre agências."
            )

            # Formulário para adicionar novo banco adicional (respeitando municípios/bancos da Sede ativa)
            if eh_sede_matriz:
                mb_b1, mb_b2, mb_b3 = st.columns([1.5, 1.8, 1.2])
                op_mb_bancos = [""] + ordenar_alfabetico_ptbr(list(insts_sede_cidade)) + ["OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)"]
                mb_banco_sel = mb_b1.selectbox("Banco / Cooperativa Adicional", op_mb_bancos, key="sel_mb_add_banco_mat")
                op_mb_muns = [""] + ordenar_alfabetico_ptbr(list(muns_sede_base)) + ["OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)"]
                mun_padrao_mb = st.session_state.get("banco_municipio") or ""
                idx_mun_mb = op_mb_muns.index(mun_padrao_mb) if mun_padrao_mb in op_mb_muns else 0
                mb_mun_sel = mb_b2.selectbox("Município da Agência", op_mb_muns, index=idx_mun_mb, key="sel_mb_add_mun_mat")
                mb_st_sel = mb_b3.selectbox("Status Inicial", STATUS_ENVIO_BANCO_OPCOES, index=0, key="sel_mb_add_st_mat")
            else:
                mb_b1, mb_b2, mb_b3 = st.columns([1.6, 1.7, 1.2])
                op_mb_muns = [""] + ordenar_alfabetico_ptbr(list(muns_sede_base)) + ["OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)"]
                mun_padrao_mb = st.session_state.get("banco_municipio") or ""
                idx_mun_mb = op_mb_muns.index(mun_padrao_mb) if mun_padrao_mb in op_mb_muns else 0
                mb_mun_sel = mb_b1.selectbox("1º Município da Agência", op_mb_muns, index=idx_mun_mb, key="sel_mb_add_mun_reg")
                insts_mb_mun = (
                    ordenar_alfabetico_ptbr(list(mapa_insts_sede[mb_mun_sel]))
                    if mb_mun_sel in mapa_insts_sede
                    else ordenar_alfabetico_ptbr(list(insts_sede_cidade))
                )
                op_mb_bancos = [""] + insts_mb_mun + ["OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)"]
                mb_banco_sel = mb_b2.selectbox("2º Banco / Cooperativa Adicional", op_mb_bancos, key=f"sel_mb_add_banco_reg_{mb_mun_sel}")
                mb_st_sel = mb_b3.selectbox("Status Inicial", STATUS_ENVIO_BANCO_OPCOES, index=0, key="sel_mb_add_st_reg")

            mb_c_b_cust, mb_c_m_cust = st.columns(2)
            mb_banco_custom = ""
            mb_mun_custom = ""
            if mb_banco_sel == "OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)":
                mb_banco_custom = mb_c_b_cust.text_input("Nome da Instituição Adicional:", key="txt_mb_banco_custom", placeholder="Ex.: SICREDI / BDMG")
            if mb_mun_sel == "OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)":
                mb_mun_custom = mb_c_m_cust.text_input("Município / UF da Agência Adicional:", key="txt_mb_mun_custom", placeholder="Ex.: Poços de Caldas - MG")

            mb_obs_in, mb_btn_col = st.columns([3.0, 1.2])
            mb_parecer_novo = mb_obs_in.text_input(
                "Observação / Parecer inicial desta agência (opcional)",
                key="txt_mb_parecer_novo",
                placeholder="Ex.: Protocolado com gerente João; aguardando liberação de recurso Pronamp",
            )
            mb_btn_col.write("")
            mb_btn_col.write("")
            if mb_btn_col.button("➕ Adicionar Banco", type="primary", use_container_width=True, key="btn_add_banco_multibanco"):
                banco_final_mb = (
                    corrigir_ortografia_e_capitalizar(mb_banco_custom, permitir_fuzzy=False, capitalizar_frases=False).upper()
                    if mb_banco_sel == "OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)"
                    else str(mb_banco_sel or "").strip()
                )
                mun_final_mb = (
                    corrigir_ortografia_e_capitalizar(mb_mun_custom, permitir_fuzzy=True, capitalizar_frases=False)
                    if mb_mun_sel == "OUTRO MUNICÍPIO (DIGITAR MANUALMENTE)"
                    else str(mb_mun_sel or "").strip()
                )
                if not banco_final_mb:
                    st.error("❌ Selecione ou digite o nome do Banco / Cooperativa adicional.")
                else:
                    banco_prin_cur = str(st.session_state.get("banco_destino") or "").strip().upper()
                    mun_prin_cur = str(st.session_state.get("banco_municipio") or "").strip().upper()
                    ja_existe_mb = (banco_final_mb.upper() == banco_prin_cur and mun_final_mb.upper() == mun_prin_cur) or any(
                        str(x.get("banco") or "").strip().upper() == banco_final_mb.upper()
                        and str(x.get("municipio") or "").strip().upper() == mun_final_mb.upper()
                        for x in bancos_extras
                    )
                    if ja_existe_mb:
                        st.warning(f"⚠️ '{banco_final_mb}' ({mun_final_mb or 'mesmo município'}) já está incluído nesta proposta.")
                    else:
                        bancos_extras.append({
                            "banco": banco_final_mb,
                            "municipio": mun_final_mb,
                            "status": mb_st_sel,
                            "parecer": corrigir_ortografia_e_capitalizar(mb_parecer_novo, permitir_fuzzy=True, capitalizar_frases=True),
                        })
                        st.session_state["bancos_adicionais"] = bancos_extras
                        executar_salvamento_automatico(origem="edicao")
                        st.toast(f"🏦 '{banco_final_mb}' adicionado ao envio multibanco!")
                        st.rerun()

            if bancos_extras:
                st.markdown("**📋 Bancos Adicionais Vinculados a esta Proposta:**")
                for i_mb, b_ex in enumerate(bancos_extras):
                    with st.container(border=True):
                        mc1, mc2, mc3, mc4 = st.columns([1.8, 1.3, 1.2, 0.7])
                        mun_ex_txt = f" — {b_ex.get('municipio')}" if b_ex.get("municipio") else ""
                        mc1.markdown(f"**{i_mb + 2}º Banco:** {b_ex.get('banco', '')}{mun_ex_txt}")

                        st_ex_cur = str(b_ex.get("status") or "AGUARDANDO ENVIO")
                        idx_st_ex = STATUS_ENVIO_BANCO_OPCOES.index(st_ex_cur) if st_ex_cur in STATUS_ENVIO_BANCO_OPCOES else 0
                        novo_st_ex = mc2.selectbox(
                            "Status",
                            STATUS_ENVIO_BANCO_OPCOES,
                            index=idx_st_ex,
                            key=f"sel_mb_status_{i_mb}_{b_ex.get('banco')}_{st_ex_cur}",
                            label_visibility="collapsed",
                        )
                        if novo_st_ex != st_ex_cur:
                            b_ex["status"] = novo_st_ex
                            st.session_state["bancos_adicionais"] = bancos_extras
                            executar_salvamento_automatico(origem="edicao")

                        if mc3.button(
                            "🏆 Tornar Principal",
                            key=f"btn_mb_promover_{i_mb}_{b_ex.get('banco')}",
                            help="Use quando este banco aprovar o crédito: ele passa a ser o Banco Principal da proposta e o anterior fica salvo na lista adicional.",
                            use_container_width=True,
                        ):
                            antigo_b = str(st.session_state.get("banco_destino") or "").strip()
                            antigo_m = str(st.session_state.get("banco_municipio") or "").strip()
                            antigo_p = str(st.session_state.get("parecer_agencia") or "").strip()
                            escolhido = bancos_extras.pop(i_mb)
                            if antigo_b and antigo_b != "OUTRA INSTITUIÇÃO (DIGITAR MANUALMENTE)":
                                bancos_extras.insert(0, {
                                    "banco": antigo_b,
                                    "municipio": antigo_m,
                                    "status": "ENVIADA / EM ANÁLISE",
                                    "parecer": antigo_p,
                                })
                            st.session_state["bancos_adicionais"] = bancos_extras
                            _agendar_campo_widget_seguro("banco_destino", escolhido.get("banco") or "")
                            _agendar_campo_widget_seguro("banco_municipio", escolhido.get("municipio") or "")
                            if escolhido.get("parecer"):
                                _agendar_campo_widget_seguro("parecer_agencia", escolhido.get("parecer"))
                            executar_salvamento_automatico(origem="edicao")
                            st.toast(f"🏆 '{escolhido.get('banco')}' definido como Banco Principal da proposta!")
                            st.rerun()

                        if mc4.button("🗑️", key=f"btn_mb_rem_{i_mb}_{b_ex.get('banco')}", help="Remover este banco adicional", use_container_width=True):
                            bancos_extras.pop(i_mb)
                            st.session_state["bancos_adicionais"] = bancos_extras
                            executar_salvamento_automatico(origem="edicao")
                            st.rerun()

                        par_ex_cur = str(b_ex.get("parecer") or "")
                        novo_par_ex = st.text_input(
                            f"Parecer / Retorno de {b_ex.get('banco', '')}",
                            value=par_ex_cur,
                            key=f"txt_mb_par_{i_mb}_{b_ex.get('banco')}",
                            placeholder="Anotações de retorno desta agência...",
                        )
                        if novo_par_ex != par_ex_cur:
                            b_ex["parecer"] = corrigir_ortografia_e_capitalizar(novo_par_ex, permitir_fuzzy=True, capitalizar_frases=True)
                            st.session_state["bancos_adicionais"] = bancos_extras
                            executar_salvamento_automatico(origem="edicao")

        p1, p2, p3, p4 = st.columns([2.2, 1.4, 1.2, 1.2])
        p1.text_input("Nome Completo do Produtor *", key=preparar_widget("cliente_nome"), on_change=cb_sync_campo, args=("cliente_nome",))
        p2.text_input(
            "CPF (11 núm.) ou CNPJ (14 núm.) *",
            key=preparar_widget("cliente_cpf"),
            max_chars=18,
            placeholder="000.000.000-00 ou 00.000.000/0000-00",
            help="Aceita exclusivamente 11 números (CPF) ou 14 números (CNPJ). Aperte Enter ou Tab para formatar.",
            on_change=cb_sync_campo,
            args=("cliente_cpf", True),
        )
        ok_cpf_ui, msg_cpf_ui, _ = validar_cpf_cnpj(st.session_state.get("_w_cliente_cpf", ""), permitir_vazio=True)
        if not ok_cpf_ui:
            p2.error(f"❌ {msg_cpf_ui}")

        p3.text_input(
            "Telefone / WhatsApp (DDD + 9 núm.)",
            key=preparar_widget("cliente_telefone"),
            max_chars=15,
            placeholder="(32) 99999-9999",
            help="Aceita exclusivamente DDD (2 dígitos) + 9 números (total de 11 dígitos).",
            on_change=cb_sync_campo,
            args=("cliente_telefone", False, False, True),
        )
        ok_tel_ui, msg_tel_ui, _ = validar_telefone_br(st.session_state.get("_w_cliente_telefone", ""), permitir_vazio=True)
        if not ok_tel_ui:
            p3.error(f"❌ {msg_tel_ui}")
        tcli_raw = list(listas_cat["TIPO_CLIENTE"])
        if st.session_state["tipo_cliente"]:
            tcli_raw.append(st.session_state["tipo_cliente"])
        tipos_cli = [""] + ordenar_alfabetico_ptbr(tcli_raw)
        p4.selectbox(
            "Tipo de Cliente",
            tipos_cli,
            key=preparar_widget_lista("tipo_cliente", tipos_cli),
            on_change=cb_sync_campo,
            args=("tipo_cliente",),
        )

        # Endereço com busca automática de CEP
        e1, e_btn, e2, e3 = st.columns([1.2, 0.9, 2.5, 1.4])
        e1.text_input("CEP", key=preparar_widget("cep"), on_change=cb_sync_campo, args=("cep",))
        e_btn.write("")
        e_btn.write("")
        e_btn.button("🔎 Buscar CEP", on_click=cb_buscar_cep, use_container_width=True)
        e2.text_input("Rua / Logradouro", key=preparar_widget("rua"), on_change=cb_sync_campo, args=("rua",))
        e3.text_input("Localidade / Comunidade", key=preparar_widget("localidade"), on_change=cb_sync_campo, args=("localidade",))

        aviso_cep = st.session_state.get("aviso_cep", "")
        if aviso_cep.startswith("ok:"):
            st.success(aviso_cep[3:])
        elif aviso_cep.startswith("info:"):
            st.info(aviso_cep[5:])
        elif aviso_cep.startswith("erro:"):
            st.warning(aviso_cep[5:])

        e4, e5, e6 = st.columns([2, 2, 0.8])
        e4.text_input("Bairro", key=preparar_widget("bairro"), on_change=cb_sync_campo, args=("bairro",))
        e5.text_input("Cidade", key=preparar_widget("cidade"), on_change=cb_sync_campo, args=("cidade",))
        e6.text_input("UF", key=preparar_widget("uf"), max_chars=2, on_change=cb_sync_campo, args=("uf",))

        # Imóvel Beneficiado
        props_atuais = st.session_state.get("propriedades_lista", [])
        opcoes_imov = ordenar_alfabetico_ptbr([
            f"{p['nome']} Mat {p['matricula']}".strip() if p.get("matricula") else p.get("nome", "")
            for p in props_atuais if p.get("nome")
        ])
        im1, im2 = st.columns([2, 1.5])
        im1.text_input(
            "Imóvel Beneficiado (Nome + Matrícula)",
            key=preparar_widget("imovel_beneficiado_texto"),
            on_change=cb_sync_campo,
            args=("imovel_beneficiado_texto",),
        )
        if opcoes_imov:
            im2.selectbox(
                "Ou selecionar imóvel salvo do cliente:",
                [""] + opcoes_imov,
                key="_w_seletor_imovel_salvo",
                on_change=cb_aplicar_imovel_salvo,
            )

        # OPERAÇÃO DE CRÉDITO
        st.markdown("#### 💰 Operação de Crédito, Linha, Itens Financiáveis e Culturas (MG)")

        grupos_presentes = {v["linha"] for v in catalogo_servicos.values()}
        grupos_ord = [g for g in GRUPOS_LINHAS_CREDITO_PADRAO if g in grupos_presentes] + ordenar_alfabetico_ptbr(
            [g for g in grupos_presentes if g not in GRUPOS_LINHAS_CREDITO_PADRAO]
        )
        linhas_disponiveis = ["TODAS AS LINHAS"] + grupos_ord
        fl1, fl2 = st.columns([1.55, 2.45])
        fl1.selectbox(
            "1º Escolha a Linha de Crédito (Agrupada)",
            linhas_disponiveis,
            key=preparar_widget_lista("filtro_linha_credito", linhas_disponiveis),
            on_change=cb_sync_campo,
            args=("filtro_linha_credito",),
            help="As linhas semelhantes foram agrupadas em 5 categorias principais (PRONAF, PRONAMP, Crédito Rural Geral, Contratos Rurais e Regularização).",
        )
        linha_filtro = st.session_state["filtro_linha_credito"]

        if linha_filtro == "TODAS AS LINHAS":
            servicos_filtrados = [""] + ordenar_alfabetico_ptbr(list(catalogo_servicos.keys()))
        else:
            servicos_filtrados = [""] + ordenar_alfabetico_ptbr([k for k, v in catalogo_servicos.items() if v["linha"] == linha_filtro])

        if st.session_state["tipo_servico"] not in servicos_filtrados:
            definir_campo("tipo_servico", "")
            definir_campo("descricao_servico", "")
            definir_campo("item_financiado", "")

        fl2.selectbox(
            "2º Modalidade / Tipo de Serviço (preenche a Ordem de Serviço automaticamente)",
            servicos_filtrados,
            format_func=lambda k: formatar_rotulo_modalidade(
                k,
                catalogo_servicos.get(k),
                mostrar_grupo=(linha_filtro == "TODAS AS LINHAS"),
            ),
            key=preparar_widget_lista("tipo_servico", servicos_filtrados),
            on_change=cb_ao_trocar_servico,
            args=(catalogo_servicos,),
        )

        op1, op2, op3 = st.columns(3)
        info_serv_atual = catalogo_servicos.get(st.session_state["tipo_servico"], {})
        itens_da_linha = list(info_serv_atual.get("itens", [])) if info_serv_atual else list(listas_cat["TODOS_ITENS"])
        if st.session_state["item_financiado"] and st.session_state["item_financiado"] != "OUTRO ITEM (DIGITAR MANUALMENTE)":
            itens_da_linha.append(st.session_state["item_financiado"])
        opcoes_item = [""] + ordenar_alfabetico_ptbr(itens_da_linha) + ["OUTRO ITEM (DIGITAR MANUALMENTE)"]

        op1.selectbox(
            "Item Financiável desta Linha",
            opcoes_item,
            key=preparar_widget_lista("item_financiado", opcoes_item),
            on_change=cb_sync_campo,
            args=("item_financiado",),
        )
        if st.session_state["item_financiado"] == "OUTRO ITEM (DIGITAR MANUALMENTE)":
            op1.text_input(
                "Digite o item financiado:",
                key=preparar_widget("item_financiado_custom"),
                on_change=cb_sync_campo,
                args=("item_financiado_custom",),
            )

        cult_raw = list(listas_cat["CULTURA"])
        if st.session_state["cultura"]:
            cult_raw.append(st.session_state["cultura"])
        lista_cult = [""] + ordenar_alfabetico_ptbr(cult_raw, manter_no_fim=("OUTRA CULTURA / ATIVIDADE",))
        op2.selectbox(
            "Cultura / Atividade Principal (Minas Gerais)",
            lista_cult,
            key=preparar_widget_lista("cultura", lista_cult),
            on_change=cb_sync_campo,
            args=("cultura",),
        )

        car_raw = list(listas_cat["CARENCIA"])
        if st.session_state["carencia"]:
            car_raw.append(st.session_state["carencia"])
        lista_car = [""] + ordenar_alfabetico_ptbr(car_raw)
        op3.selectbox(
            "Carência",
            lista_car,
            key=preparar_widget_lista("carencia", lista_car),
            on_change=cb_sync_campo,
            args=("carencia",),
        )

        op4, op5 = st.columns(2)
        op4.text_input(
            "Valor Proposto (R$)",
            key=preparar_widget_moeda("valor_proposto"),
            on_change=cb_sync_campo,
            args=("valor_proposto", False, True),
            placeholder="Ex.: R$ 10.000,00",
            help="Digite o valor (com ou sem R$) e aperte Enter ou Tab para formatar automaticamente no padrão R$ 10.000,00.",
        )

        cont_raw = df_contabilidades["nome"].tolist()
        mapa_cnpj = dict(zip(df_contabilidades["nome"], df_contabilidades["cnpj"]))
        if st.session_state["contabilidade_nome"]:
            cont_raw.append(st.session_state["contabilidade_nome"])
        nomes_cont = [""] + ordenar_alfabetico_ptbr(cont_raw)
        op5.selectbox(
            "Contabilidade do Produtor",
            nomes_cont,
            key=preparar_widget_lista("contabilidade_nome", nomes_cont),
            on_change=cb_sync_campo,
            args=("contabilidade_nome",),
        )
        st.session_state["contabilidade_cnpj"] = fmt_doc(mapa_cnpj.get(st.session_state["contabilidade_nome"], ""))

        # ========================================================================
        # GARANTIA REAL (TIPO, NOME DO IMÓVEL E NÚMERO DA MATRÍCULA)
        # ========================================================================
        st.markdown("#### 🛡️ Garantia Real da Operação")
        gar_raw = list(listas_cat.get("GARANTIA_REAL", TIPOS_GARANTIA_REAL_PADRAO))
        if st.session_state.get("garantia_real_tipo"):
            gar_raw.append(st.session_state["garantia_real_tipo"])
        opcoes_garantia = [""] + ordenar_alfabetico_ptbr(gar_raw)

        opcoes_imov_gar = ordenar_alfabetico_ptbr([
            f"{p['nome']} | Mat. {p['matricula']}".strip() if p.get("matricula") else p.get("nome", "")
            for p in props_atuais if p.get("nome")
        ])

        g1, g2, g3 = st.columns([1.8, 1.6, 1.0])
        g1.selectbox(
            "Tipo de Garantia Real",
            opcoes_garantia,
            key=preparar_widget_lista("garantia_real_tipo", opcoes_garantia),
            on_change=cb_sync_campo,
            args=("garantia_real_tipo",),
        )
        g2.text_input(
            "Nome do Imóvel em Garantia",
            key=preparar_widget("garantia_real_imovel"),
            on_change=cb_sync_campo,
            args=("garantia_real_imovel",),
            placeholder="Ex.: Fazenda Boa Vista",
        )
        g3.text_input(
            "Nº da Matrícula (Garantia)",
            key=preparar_widget("garantia_real_matricula"),
            on_change=cb_sync_campo,
            args=("garantia_real_matricula",),
            placeholder="Ex.: 12.345",
        )
        if opcoes_imov_gar:
            st.selectbox(
                "Preencher Garantia Real a partir de um imóvel salvo do cliente (opcional):",
                [""] + opcoes_imov_gar,
                key="_w_seletor_imovel_garantia",
                on_change=cb_aplicar_imovel_garantia,
            )

        # ========================================================================
        # DEMARCAÇÃO GEORREFERENCIADA COMPLETA (DESENHO NO MAPA + CAR + SICOR + EXPORTAÇÕES)
        # ========================================================================
        item_atual_gleba = (
            st.session_state.get("item_financiado_custom", "")
            if st.session_state.get("item_financiado") == "OUTRO ITEM (DIGITAR MANUALMENTE)"
            else st.session_state.get("item_financiado", "")
        )
        exige_gleba = item_exige_gleba_kml(
            st.session_state.get("tipo_servico", ""),
            item_atual_gleba,
            st.session_state.get("cultura", ""),
        )
        glebas_salvas = list(st.session_state.get("glebas_kml") or [])
        camadas_car_salvas = list(st.session_state.get("camadas_car") or [])
        area_total_ha = round(sum(float(g.get("area_ha") or 0.0) for g in glebas_salvas), 4)

        partes_tit_g = []
        if glebas_salvas:
            partes_tit_g.append(f"{len(glebas_salvas)} gleba(s) | {area_total_ha:.4f} ha".replace(".", ","))
        if camadas_car_salvas:
            partes_tit_g.append(f"{len(camadas_car_salvas)} camada(s) CAR")

        titulo_exp_gleba = (
            "🛰️ Demarcação Georreferenciada (CAR, Mapa Interativo & SICOR) — " + " • ".join(partes_tit_g)
            if partes_tit_g
            else (
                "🛰️ Demarcação Georreferenciada (CAR, Mapa Interativo & SICOR) — Recomendada para Plantio / Reformas"
                if exige_gleba
                else "🛰️ Demarcação Georreferenciada (CAR, Mapa Interativo & SICOR) — Opcional"
            )
        )

        tem_car_geo = bool(st.session_state.get("numero_car") or st.session_state.get("_car_resultado_pendente") or camadas_car_salvas)
        with st.expander(titulo_exp_gleba, expanded=bool(exige_gleba or glebas_salvas or tem_car_geo)):
            if exige_gleba:
                st.info(
                    "🌱 **Item de Plantio / Reforma identificado:** carregue o **CAR (SICAR ou .ZIP)** como referência de fundo "
                    "e desenhe a gleba financiada diretamente no mapa de satélite abaixo — com validação automática para **SICOR e Bancos**."
                )
            else:
                st.caption(
                    "Consulte o **CAR (SICAR)**, importe **Shapefile CAR (.zip)** ou **Google Earth (.kml/.kmz)**, "
                    "ou desenhe diretamente no mapa de satélite com cálculo de área ao vivo e exportação completa (PDF, Shapefile SIRGAS 2000, Excel UTM, KML, KMZ e GeoJSON)."
                )

            tab_geo_car, tab_geo_arq, tab_geo_desenho = st.tabs([
                "🌿 1. Consultar via CAR (SICAR)",
                "🌍 2. Importar Arquivo (.ZIP CAR / .KML / .KMZ)",
                "✏️ 3. Desenhar Direto no Mapa / Coordenadas",
            ])

            # ----------------------------------------------------------------
            # SUB-ABA GEO 1: CONSULTA DIRETA VIA CAR (SICAR)
            # ----------------------------------------------------------------
            with tab_geo_car:
                st.caption(
                    "Consulte o perímetro oficial pelo **Nº do Recibo CAR** na base pública do SICAR ou puxe automaticamente "
                    "do Recibo CAR já anexado na aba Documentos."
                )

                cc1, cc2, cc3 = st.columns([2.3, 1.0, 1.1])
                cc1.text_input(
                    "Número de Registro / Recibo CAR *",
                    key=preparar_widget("numero_car"),
                    on_change=cb_sync_campo,
                    args=("numero_car",),
                    placeholder="Ex.: MG-3122306-4D7E91B8A2C34E5F9A1B2C3D4E5F6789",
                )
                cc2.write("")
                cc2.write("")
                btn_buscar_car = cc2.button(
                    "🔍 Consultar CAR",
                    type="primary",
                    use_container_width=True,
                    key="btn_consultar_car_sicar",
                )
                cc3.write("")
                cc3.write("")
                btn_puxar_pdf_car = cc3.button(
                    "📄 Puxar do Recibo PDF",
                    use_container_width=True,
                    key="btn_extrair_car_pdf_anexo",
                    help="Localiza automaticamente o número do CAR dentro do Recibo/Demonstrativo CAR já anexado na aba Documentos.",
                )

                if btn_puxar_pdf_car:
                    pid_c_pdf = st.session_state.get("proposta_id_edicao")
                    achou_car_pdf = ""
                    if pid_c_pdf:
                        docs_c = listar_documentos_proposta_db(pid_c_pdf, incluir_bytes=False)
                        ordenados_c = sorted(docs_c, key=lambda x: 0 if x.get("tipo_documento") == "CAR" else 1)
                        for dc in ordenados_c:
                            if str(dc.get("mime_type") or "") == "application/pdf":
                                dfull_c = obter_documento_completo_db(dc["id"])
                                if dfull_c:
                                    achou_car_pdf = extrair_numero_car_de_texto_ou_pdf(dfull_c["conteudo_bytes"], nome_arquivo=dc.get("nome_arquivo") or "")
                                    if achou_car_pdf:
                                        break
                    if achou_car_pdf:
                        definir_campo("numero_car", achou_car_pdf)
                        st.success(f"✅ Número do CAR extraído do PDF anexado: **`{achou_car_pdf}`**! Agora clique em **🔍 Consultar CAR**.")
                        st.rerun()
                    else:
                        st.warning("Nenhum número de recibo CAR encontrado nos PDFs anexados desta proposta.")

                if btn_buscar_car:
                    num_car_in = st.session_state.get("numero_car") or st.session_state.get("_w_numero_car") or ""
                    ok_fmt_c, cod_norm_c, _, msg_fmt_c = normalizar_numero_car(num_car_in)
                    if not ok_fmt_c:
                        st.error(f"❌ {msg_fmt_c}")
                    else:
                        definir_campo("numero_car", cod_norm_c)
                        with st.spinner(f"Consultando perímetro georreferenciado no SICAR ({cod_norm_c})..."):
                            ok_sicar, glebas_car, meta_car, msg_sicar = consultar_poligono_car_online(cod_norm_c)
                        if ok_sicar and glebas_car:
                            st.session_state["car_consulta_dados"] = meta_car
                            st.session_state["_car_resultado_pendente"] = {
                                "glebas": glebas_car,
                                "meta": meta_car,
                                "mensagem": msg_sicar,
                            }
                            if meta_car.get("municipio_uf") and not st.session_state.get("geo_municipio"):
                                definir_campo("geo_municipio", meta_car["municipio_uf"])
                            st.session_state.setdefault("checklist_docs", {})["imov_CAR"] = True
                            st.session_state.setdefault("_pendentes_chk_widgets", []).append("imov_CAR")
                            st.rerun()
                        else:
                            st.warning(f"⚠️ {msg_sicar}")

                res_car_pend = st.session_state.get("_car_resultado_pendente")
                if res_car_pend and res_car_pend.get("glebas"):
                    meta_c = res_car_pend.get("meta") or {}
                    gl_c = res_car_pend["glebas"]
                    st_c_str = str(meta_c.get("status_car") or "")
                    eh_alerta_st = any(k in st_c_str.upper() for k in ("SUSPENSO", "CANCELADO", "PENDENTE"))
                    if eh_alerta_st:
                        st.warning(f"⚠️ **Resultado SICAR:** {res_car_pend.get('mensagem')}")
                    else:
                        st.success(f"✅ **Resultado SICAR:** {res_car_pend.get('mensagem')}")

                    mc1, mc2, mc3, mc4 = st.columns(4)
                    mc1.metric("Área Oficial CAR", f"{float(meta_c.get('area_car_ha') or 0.0):.4f} ha".replace(".", ","))
                    mc2.metric("Município / UF", meta_c.get("municipio_uf") or "—")
                    mc3.metric("Situação CAR", meta_c.get("ind_status_raw") or "ATIVO")
                    mc4.metric("Polígonos", len(gl_c))

                    b_car_ref, b_car_add, b_car_rep = st.columns(3)
                    if b_car_ref.button(
                        "🗺️ Usar como Referência CAR (Fundo do Mapa)",
                        type="primary",
                        use_container_width=True,
                        key="btn_car_como_ref",
                        help="Desenha o contorno oficial do CAR em azul tracejado no fundo do mapa para você demarcar os talhões financiados dentro dele.",
                    ):
                        novas_ref = []
                        for gc_item in gl_c:
                            c_ref = dict(gc_item)
                            c_ref["camada_tipo"] = "PERIMETRO_CAR"
                            c_ref["cor"] = ESTILO_CAMADAS_CAR["PERIMETRO_CAR"]["cor"]
                            novas_ref.append(c_ref)
                        st.session_state["camadas_car"] = novas_ref
                        st.session_state.pop("_car_resultado_pendente", None)
                        sincronizar_anexo_geo()
                        executar_salvamento_automatico(origem="edicao")
                        st.success("✅ Perímetro do CAR fixado como camada de referência no mapa!")
                        st.rerun()

                    if b_car_add.button(
                        "➕ Anexar como Gleba Financiada",
                        use_container_width=True,
                        key="btn_add_car_glebas",
                    ):
                        lista_atual_g = list(st.session_state.get("glebas_kml") or [])
                        lista_atual_g.extend(gl_c)
                        st.session_state["glebas_kml"] = lista_atual_g
                        # Também guarda como referência CAR para conferência
                        if not st.session_state.get("camadas_car"):
                            st.session_state["camadas_car"] = [
                                {**dict(x), "camada_tipo": "PERIMETRO_CAR", "cor": ESTILO_CAMADAS_CAR["PERIMETRO_CAR"]["cor"]}
                                for x in gl_c
                            ]
                        st.session_state.pop("_car_resultado_pendente", None)
                        sincronizar_anexo_geo()
                        executar_salvamento_automatico(origem="edicao")
                        st.success("✅ Perímetro do CAR anexado às glebas da proposta!")
                        st.rerun()

                    if glebas_salvas:
                        if b_car_rep.button(
                            "🔄 Substituir Glebas Atuais",
                            use_container_width=True,
                            key="btn_rep_car_glebas",
                        ):
                            st.session_state["glebas_kml"] = list(gl_c)
                            st.session_state.pop("_car_resultado_pendente", None)
                            sincronizar_anexo_geo()
                            executar_salvamento_automatico(origem="edicao")
                            st.success("🔄 Glebas substituídas pelo perímetro oficial do CAR!")
                            st.rerun()

                st.caption(
                    "🌐 Portal oficial para consulta visual ou download manual de Shapefile (`.zip`): "
                    "[Consulta Pública do CAR (SICAR)](https://consulta.car.gov.br/)"
                )

            # ----------------------------------------------------------------
            # SUB-ABA GEO 2: IMPORTAR ARQUIVO (.ZIP CAR COM TODAS AS CAMADAS / .KML / .KMZ)
            # ----------------------------------------------------------------
            with tab_geo_arq:
                st.caption(
                    "Ao enviar um `.zip` baixado do CAR (`consulta.car.gov.br`), o sistema lê automaticamente **todas as camadas** "
                    "(**Perímetro do Imóvel**, **APP**, **Reserva Legal**, **Área Consolidada** e **Vegetação Nativa**)."
                )
                up_kml = st.file_uploader(
                    "📂 Selecione Shapefile do CAR (.zip) ou arquivo do Google Earth (.kml / .kmz)",
                    type=["zip", "kml", "kmz"],
                    key="uploader_gleba_kml",
                )
                if up_kml is not None:
                    eh_zip_up = str(up_kml.name or "").lower().endswith(".zip")
                    if eh_zip_up:
                        destino_zip = st.radio(
                            "Como deseja importar este arquivo .ZIP do CAR?",
                            options=[
                                "🗺️ Como Camadas de Referência CAR no fundo do mapa (Perímetro + APP + RL — ideal para desenhar talhões dentro)",
                                "🌱 Como Gleba(s) Financiada(s) diretamente (usa o Perímetro como gleba + APP/RL como alerta)",
                            ],
                            index=0,
                            key="rad_destino_zip_car",
                        )
                        if st.button("📥 Processar Camadas do Arquivo .ZIP do CAR", type="primary", use_container_width=True, key="btn_proc_zip_car_full"):
                            try:
                                raw_z = up_kml.getvalue()
                                camadas_lidas = importar_todas_camadas_car_zip(up_kml.name, raw_z)
                                if not camadas_lidas:
                                    # Fallback caso seja um .zip contendo .kml
                                    novas_g_fb = importar_arquivo_kml_kmz(up_kml.name, raw_z)
                                    if novas_g_fb:
                                        lista_g = list(st.session_state.get("glebas_kml") or [])
                                        lista_g.extend(novas_g_fb)
                                        st.session_state["glebas_kml"] = lista_g
                                        sincronizar_anexo_geo()
                                        executar_salvamento_automatico(origem="edicao")
                                        st.success(f"✅ {len(novas_g_fb)} gleba(s) KML importada(s) de '{up_kml.name}'!")
                                        st.rerun()
                                    else:
                                        st.warning("Nenhum polígono (.shp ou .kml) encontrado neste arquivo .ZIP.")
                                else:
                                    # Salva TODAS as camadas como referência CAR (para mapa e validador SICOR/APP/RL)
                                    cams_atuais = list(st.session_state.get("camadas_car") or [])
                                    cams_atuais.extend(camadas_lidas)
                                    st.session_state["camadas_car"] = cams_atuais
                                    if destino_zip.startswith("🌱"):
                                        perims = [c for c in camadas_lidas if c["camada_tipo"] == "PERIMETRO_CAR"] or camadas_lidas[:1]
                                        lista_g = list(st.session_state.get("glebas_kml") or [])
                                        for pm in perims:
                                            lista_g.append({
                                                "nome": pm["nome"],
                                                "tipo": "Polígono",
                                                "area_ha": pm["area_ha"],
                                                "perimetro_m": pm["perimetro_m"],
                                                "centro_lat": pm["centro_lat"],
                                                "centro_lon": pm["centro_lon"],
                                                "vertices": pm["vertices"],
                                                "coordenadas": pm["coordenadas"],
                                                "observacao": f"Importado de {pm['arquivo_origem']}",
                                                "arquivo_origem": up_kml.name,
                                            })
                                        st.session_state["glebas_kml"] = lista_g
                                    st.session_state.setdefault("checklist_docs", {})["imov_CAR"] = True
                                    st.session_state.setdefault("_pendentes_chk_widgets", []).append("imov_CAR")
                                    sincronizar_anexo_geo()
                                    executar_salvamento_automatico(origem="edicao")
                                    tipos_ach = sorted({ESTILO_CAMADAS_CAR.get(c["camada_tipo"], {}).get("rotulo", c["camada_tipo"]) for c in camadas_lidas})
                                    st.success(f"✅ {len(camadas_lidas)} camada(s) CAR carregada(s): " + ", ".join(tipos_ach))
                                    st.rerun()
                            except Exception as exc_zip:
                                st.error(f"❌ Erro ao ler o arquivo .ZIP: {exc_zip}")
                    else:
                        if st.button("📥 Processar e Anexar Glebas do Arquivo KML/KMZ", type="primary", use_container_width=True, key="btn_proc_kml_kmz"):
                            try:
                                novas_g = importar_arquivo_kml_kmz(up_kml.name, up_kml.getvalue())
                                if novas_g:
                                    lista_atual_g = list(st.session_state.get("glebas_kml") or [])
                                    lista_atual_g.extend(novas_g)
                                    st.session_state["glebas_kml"] = lista_atual_g
                                    sincronizar_anexo_geo()
                                    executar_salvamento_automatico(origem="edicao")
                                    st.success(f"✅ {len(novas_g)} gleba(s) importada(s) de '{up_kml.name}'!")
                                    st.rerun()
                                else:
                                    st.warning("Nenhuma coordenada/polígono encontrada neste arquivo.")
                            except Exception as exc_kml:
                                st.error(f"❌ Erro ao ler o arquivo: {exc_kml}")

            # ----------------------------------------------------------------
            # SUB-ABA GEO 3: BUSCA NO MAPA + DESENHO DIRETO (SEM COPIAR/COLAR)
            # ----------------------------------------------------------------
            with tab_geo_desenho:
                # Busca rápida por Município, Comunidade ou Coordenada para centralizar o mapa
                bc_m1, bc_m2 = st.columns([3.0, 1.1])
                termo_mapa_in = bc_m1.text_input(
                    "🔎 Centralizar Mapa por Município, Comunidade ou Coordenada (Lat, Lon):",
                    key="txt_busca_mapa_geo",
                    placeholder="Ex.: Poços de Caldas, Divino, Andradas ou -21.7878, -46.5619",
                )
                bc_m2.write("")
                bc_m2.write("")
                if bc_m2.button("🎯 Ir para Local", use_container_width=True, key="btn_ir_local_mapa"):
                    res_loc = buscar_coordenada_local_online(termo_mapa_in)
                    if res_loc:
                        st.session_state["_mapa_centro_manual"] = (res_loc[0], res_loc[1], 15)
                        st.toast(f"🎯 Mapa centralizado em: {res_loc[2]}")
                        st.rerun()
                    else:
                        st.warning("Localidade não encontrada. Tente informar o nome da cidade + MG ou a coordenada (lat, lon).")

                # Determina centro inicial do mapa (busca manual > glebas > CAR > cidade do produtor > sede ativa)
                if st.session_state.get("_mapa_centro_manual"):
                    c_lat_m, c_lon_m, c_zoom_m = st.session_state["_mapa_centro_manual"]
                else:
                    c_lat_m, c_lon_m, c_zoom_m = resolver_centro_inicial_mapa(
                        glebas_salvas,
                        camadas_car=camadas_car_salvas,
                        sede_ativa=st.session_state.get("sede_regularize") or "",
                        cidade_cliente=st.session_state.get("cidade") or "",
                    )

                if TEM_FOLIUM_INTERATIVO:
                    st.caption(
                        "✏️ **Desenho Direto Ativado:** use o ícone de **Polígono (⬠)** no canto esquerdo do mapa para demarcar "
                        "os cantos da gleba (ou o lápis para editar vértices arrastando) e clique em **💾 Salvar Gleba Desenhada** logo abaixo — sem copiar nem colar coordenadas!"
                    )
                    m_fol = folium.Map(location=[c_lat_m, c_lon_m], zoom_start=c_zoom_m, tiles=None, control_scale=True)
                    folium.TileLayer(
                        tiles="https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}",
                        attr="Google Híbrido",
                        name="🛰️ Google Híbrido (Satélite + Estradas)",
                        max_zoom=20,
                        overlay=False,
                        control=True,
                    ).add_to(m_fol)
                    folium.TileLayer(
                        tiles="https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
                        attr="Google Satélite",
                        name="🛰️ Google Satélite Puro",
                        max_zoom=20,
                        overlay=False,
                        control=True,
                    ).add_to(m_fol)
                    folium.TileLayer(
                        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                        attr="Esri World Imagery",
                        name="🌍 Esri Satélite",
                        max_zoom=19,
                        overlay=False,
                        control=True,
                    ).add_to(m_fol)
                    folium.TileLayer(
                        tiles="OpenStreetMap",
                        name="🗺️ Mapa de Ruas (OSM)",
                        overlay=False,
                        control=True,
                    ).add_to(m_fol)

                    # Camadas de Referência CAR (fundo colorido por tipo)
                    todos_bounds_m = []
                    if camadas_car_salvas:
                        fg_car = folium.FeatureGroup(name="🌿 Camadas CAR (Referência)", show=True)
                        for c_item in camadas_car_salvas:
                            pts_c = c_item.get("coordenadas") or []
                            if len(pts_c) < 3:
                                continue
                            todos_bounds_m.extend(pts_c)
                            est_c = ESTILO_CAMADAS_CAR.get(c_item.get("camada_tipo"), ESTILO_CAMADAS_CAR["OUTRA_CAMADA"])
                            folium.Polygon(
                                locations=pts_c,
                                color=est_c["cor"],
                                weight=2.5,
                                dash_array=est_c["dash"],
                                fill=True,
                                fill_color=est_c["fill"],
                                fill_opacity=est_c["opac"],
                                tooltip=f"{c_item.get('nome', 'CAR')} ({float(c_item.get('area_ha') or 0.0):.4f} ha)",
                            ).add_to(fg_car)
                        fg_car.add_to(m_fol)

                    # Glebas Financiadas / Demarcadas (verde em destaque)
                    if glebas_salvas:
                        fg_gl = folium.FeatureGroup(name="🌱 Glebas Financiadas / Demarcadas", show=True)
                        for idx_gm, gm in enumerate(glebas_salvas, start=1):
                            pts_g = gm.get("coordenadas") or []
                            if not pts_g:
                                continue
                            todos_bounds_m.extend(pts_g)
                            tip_g = f"<b>{gm.get('nome') or f'Gleba {idx_gm}'}</b><br/>Área: {float(gm.get('area_ha') or 0.0):.4f} ha<br/>Perímetro: {float(gm.get('perimetro_m') or 0.0):.1f} m"
                            if gm.get("tipo", "Polígono") == "Polígono" and len(pts_g) >= 3:
                                folium.Polygon(
                                    locations=pts_g,
                                    color="#22C55E",
                                    weight=3,
                                    fill=True,
                                    fill_color="#166534",
                                    fill_opacity=0.35,
                                    popup=folium.Popup(tip_g, max_width=260),
                                    tooltip=f"{gm.get('nome') or f'Gleba {idx_gm}'} ({float(gm.get('area_ha') or 0.0):.4f} ha)",
                                ).add_to(fg_gl)
                            elif gm.get("tipo") == "Linha" and len(pts_g) >= 2:
                                folium.PolyLine(locations=pts_g, color="#FACC15", weight=4, popup=tip_g).add_to(fg_gl)
                            else:
                                folium.Marker(location=pts_g[0], popup=tip_g).add_to(fg_gl)
                        fg_gl.add_to(m_fol)

                    # Ajusta zoom automático se não houve busca manual recente
                    if todos_bounds_m and not st.session_state.get("_mapa_centro_manual"):
                        lats_b = [p[0] for p in todos_bounds_m]
                        lons_b = [p[1] for p in todos_bounds_m]
                        m_fol.fit_bounds([[min(lats_b), min(lons_b)], [max(lats_b), max(lons_b)]], padding=[24, 24])

                    # Ferramentas de Desenho Direto + GPS + Medição
                    FoliumDraw(
                        export=False,
                        position="topleft",
                        draw_options={
                            "polyline": True,
                            "polygon": {"allowIntersection": False, "showArea": True, "metric": True},
                            "rectangle": {"showArea": True, "metric": True},
                            "circle": False,
                            "circlemarker": False,
                            "marker": True,
                        },
                        edit_options={"edit": True, "remove": True},
                    ).add_to(m_fol)
                    try:
                        FoliumLocate(auto_start=False, strings={"title": "Ir para minha localização (GPS)"}).add_to(m_fol)
                        FoliumMeasure(position="topright", primary_length_unit="meters", primary_area_unit="hectares").add_to(m_fol)
                    except Exception:
                        pass
                    folium.LayerControl(collapsed=True).add_to(m_fol)

                    mapa_nonce = int(st.session_state.get("_mapa_draw_nonce", 0))
                    ret_mapa = st_folium(
                        m_fol,
                        height=440,
                        use_container_width=True,
                        returned_objects=["last_active_drawing", "all_drawings"],
                        key=f"mapa_folium_regularize_{st.session_state.get('proposta_id_edicao') or 0}_{mapa_nonce}",
                    )

                    desenho_ativo = (ret_mapa or {}).get("last_active_drawing")
                    if not desenho_ativo and (ret_mapa or {}).get("all_drawings"):
                        desenho_ativo = ret_mapa["all_drawings"][-1]

                    if desenho_ativo:
                        tipo_des, pts_des = extrair_geometria_desenho_folium(desenho_ativo)
                        if tipo_des and pts_des:
                            a_des_ha, p_des_m, clat_des, clon_des = calcular_metricas_gleba(pts_des, tipo_des)
                            alq_des_mg = a_des_ha / 4.84 if a_des_ha > 0 else 0.0
                            with st.container(border=True):
                                st.success(
                                    f"📐 **Desenho Capturado no Mapa ({tipo_des}):** **{a_des_ha:.4f} ha** "
                                    f"({alq_des_mg:.2f} alq. MG) | Perímetro: **{p_des_m:.1f} m** | **{len(pts_des)} vértice(s)**.".replace(".", ",")
                                )
                                with st.form(f"form_salvar_desenho_mapa_{mapa_nonce}", clear_on_submit=True):
                                    fd1, fd2 = st.columns([1.6, 1.8])
                                    nome_des_g = fd1.text_input(
                                        "Nome da Gleba / Talhão *",
                                        value=f"Talhão {len(glebas_salvas) + 1}",
                                        placeholder="Ex.: Talhão 01 - Café Catuaí",
                                    )
                                    obs_des_g = fd2.text_input(
                                        "Observação técnica (opcional)",
                                        placeholder="Ex.: Lavoura em produção 3,0 x 0,7 m",
                                    )
                                    if st.form_submit_button("💾 Salvar Gleba Desenhada Direto do Mapa", type="primary", use_container_width=True):
                                        nome_limpo_d = corrigir_ortografia_e_capitalizar(nome_des_g, permitir_fuzzy=True, capitalizar_frases=False) or f"Gleba {len(glebas_salvas) + 1}"
                                        obs_limpa_d = corrigir_ortografia_e_capitalizar(obs_des_g, permitir_fuzzy=True, capitalizar_frases=True)
                                        lista_g_d = list(st.session_state.get("glebas_kml") or [])
                                        lista_g_d.append({
                                            "nome": nome_limpo_d,
                                            "tipo": tipo_des,
                                            "area_ha": a_des_ha,
                                            "perimetro_m": p_des_m,
                                            "centro_lat": clat_des,
                                            "centro_lon": clon_des,
                                            "vertices": len(pts_des),
                                            "coordenadas": pts_des,
                                            "observacao": obs_limpa_d,
                                            "arquivo_origem": "Desenho Direto no Mapa",
                                        })
                                        st.session_state["glebas_kml"] = lista_g_d
                                        st.session_state["_mapa_draw_nonce"] = mapa_nonce + 1
                                        st.session_state.pop("_mapa_centro_manual", None)
                                        sincronizar_anexo_geo()
                                        executar_salvamento_automatico(origem="edicao")
                                        st.success(f"✅ Gleba '{nome_limpo_d}' salva ({a_des_ha:.4f} ha)!")
                                        st.rerun()
                else:
                    components.html(
                        montar_html_mapa_satelite_avancado(
                            glebas_salvas,
                            camadas_car=camadas_car_salvas,
                            centro_lat=c_lat_m,
                            centro_lon=c_lon_m,
                            zoom=c_zoom_m,
                        ),
                        height=495,
                    )

                # Formulário manual opcional (para digitar/colar coordenadas manualmente)
                with st.expander("⌨️ Digitar / Colar Coordenadas Manualmente (Opcional)", expanded=not TEM_FOLIUM_INTERATIVO):
                    with st.form("form_demarcacao_manual_gleba", clear_on_submit=True):
                        gm1, gm2 = st.columns([1.8, 1.0])
                        nome_nova_g = gm1.text_input("Nome da Gleba / Talhão *", placeholder="Ex.: Talhão 01 - Plantio Café")
                        tipo_nova_g = gm2.selectbox("Geometria", ["Polígono", "Linha", "Ponto"])
                        coords_nova_g = st.text_area(
                            "Coordenadas (latitude, longitude — uma por linha ou separadas por ';')",
                            height=68,
                            placeholder="-20.612100, -42.152300 ; -20.612500, -42.151000 ; -20.613400, -42.151800",
                        )
                        obs_nova_g = st.text_input("Observação técnica da gleba (opcional)", placeholder="Ex.: Lavoura nova espaçamento 3,0 x 0,7 m")
                        if st.form_submit_button("📍 Salvar Gleba por Coordenadas", use_container_width=True):
                            pts_man = []
                            for ped in re.split(r"[;\n]+", coords_nova_g or ""):
                                ped = ped.strip()
                                if not ped:
                                    continue
                                partes_c = [x.strip() for x in ped.split(",")]
                                if len(partes_c) >= 2:
                                    try:
                                        lat_m = float(partes_c[0])
                                        lon_m = float(partes_c[1])
                                        if -90.0 <= lat_m <= 90.0 and -180.0 <= lon_m <= 180.0:
                                            pts_man.append([round(lat_m, 7), round(lon_m, 7)])
                                    except ValueError:
                                        pass
                            min_pts = 3 if tipo_nova_g == "Polígono" else (2 if tipo_nova_g == "Linha" else 1)
                            if not nome_nova_g.strip():
                                st.error("❌ Informe o Nome da Gleba / Talhão.")
                            elif len(pts_man) < min_pts:
                                st.error(f"❌ Para '{tipo_nova_g}', informe pelo menos {min_pts} coordenada(s) válida(s) no formato latitude, longitude.")
                            else:
                                a_ha, p_m, clat, clon = calcular_metricas_gleba(pts_man, tipo_nova_g)
                                lista_atual_g = list(st.session_state.get("glebas_kml") or [])
                                lista_atual_g.append({
                                    "nome": corrigir_ortografia_e_capitalizar(nome_nova_g, permitir_fuzzy=True, capitalizar_frases=False),
                                    "tipo": tipo_nova_g,
                                    "area_ha": a_ha,
                                    "perimetro_m": p_m,
                                    "centro_lat": clat,
                                    "centro_lon": clon,
                                    "vertices": len(pts_man),
                                    "coordenadas": pts_man,
                                    "observacao": corrigir_ortografia_e_capitalizar(obs_nova_g, permitir_fuzzy=True, capitalizar_frases=True),
                                    "arquivo_origem": "Coordenadas Manuais",
                                })
                                st.session_state["glebas_kml"] = lista_atual_g
                                sincronizar_anexo_geo()
                                executar_salvamento_automatico(origem="edicao")
                                st.success(f"✅ Gleba '{nome_nova_g.strip()}' salva ({a_ha:.4f} ha)!")
                                st.rerun()

            # ----------------------------------------------------------------
            # RESUMO DAS CAMADAS CAR DE REFERÊNCIA (QUANDO CARREGADAS)
            # ----------------------------------------------------------------
            if camadas_car_salvas:
                c_car_info, c_car_limpar = st.columns([3.2, 1.0])
                res_cams = ", ".join(
                    f"**{c.get('nome')}** ({float(c.get('area_ha') or 0.0):.2f} ha)".replace(".", ",")
                    for c in camadas_car_salvas[:5]
                )
                if len(camadas_car_salvas) > 5:
                    res_cams += f" +{len(camadas_car_salvas) - 5} camada(s)"
                c_car_info.info(f"🌿 **Camadas CAR de Referência no Mapa ({len(camadas_car_salvas)}):** {res_cams}")
                if c_car_limpar.button("🧹 Limpar Ref. CAR", key="btn_limpar_camadas_car", use_container_width=True):
                    st.session_state["camadas_car"] = []
                    sincronizar_anexo_geo()
                    executar_salvamento_automatico(origem="edicao")
                    st.rerun()

            # ----------------------------------------------------------------
            # VALIDADOR AUTOMÁTICO SICOR / BANCOS + TABELA + EXPORTAÇÃO COMPLETA
            # ----------------------------------------------------------------
            if glebas_salvas:
                val_sicor = validar_glebas_sicor(
                    glebas_salvas,
                    camadas_car=camadas_car_salvas,
                    propriedades_lista=st.session_state.get("propriedades_lista") or [],
                )
                with st.container(border=True):
                    vs1, vs2 = st.columns([3.0, 1.2])
                    if val_sicor["status"] == "OK":
                        vs1.success(f"🛡️ **Validador Automático SICOR & Bancos (Res. CMN 5.193/2024):** {val_sicor['status_rotulo']}")
                    elif val_sicor["status"] == "ALERTA":
                        vs1.warning(f"🛡️ **Validador Automático SICOR & Bancos (Res. CMN 5.193/2024):** {val_sicor['status_rotulo']}")
                    else:
                        vs1.error(f"🛡️ **Validador Automático SICOR & Bancos (Res. CMN 5.193/2024):** {val_sicor['status_rotulo']}")

                    if val_sicor.get("tem_duplicados"):
                        if vs2.button("🔧 Limpar Vértices Duplicados", key="btn_limpar_verts_dup", use_container_width=True):
                            gl_limpas, qtd_rem_v = limpar_vertices_duplicados_glebas(glebas_salvas)
                            st.session_state["glebas_kml"] = gl_limpas
                            sincronizar_anexo_geo()
                            executar_salvamento_automatico(origem="edicao")
                            st.toast(f"🔧 {qtd_rem_v} vértice(s) duplicado(s) removido(s)!")
                            st.rerun()

                    for err_s in val_sicor.get("erros") or []:
                        st.error(f"❌ {err_s}")
                    for al_s in val_sicor.get("alertas") or []:
                        st.warning(f"⚠️ {al_s}")
                    if val_sicor.get("aprovacoes"):
                        st.caption("✅ " + "  •  ".join(val_sicor["aprovacoes"]))

                df_gl = pd.DataFrame([
                    {
                        "#": idx_g + 1,
                        "Gleba / Talhão": g.get("nome", ""),
                        "Tipo": g.get("tipo", "Polígono"),
                        "Área (ha)": round(float(g.get("area_ha") or 0.0), 4),
                        "Alq. MG": round(float(g.get("area_ha") or 0.0) / 4.84, 2) if float(g.get("area_ha") or 0.0) > 0 else 0.0,
                        "Perímetro (m)": round(float(g.get("perimetro_m") or 0.0), 2),
                        "Vértices": int(g.get("vertices") or len(g.get("coordenadas") or [])),
                        "Centro UTM (SIRGAS 2000)": (
                            (lambda e, n, f: f"E {e:.1f} / N {n:.1f} ({f})")(*latlon_para_utm_sirgas2000(g["centro_lat"], g["centro_lon"]))
                            if (g.get("centro_lat") is not None and g.get("centro_lon") is not None)
                            else ""
                        ),
                        "Origem": g.get("arquivo_origem", ""),
                    }
                    for idx_g, g in enumerate(glebas_salvas)
                ])
                st.dataframe(df_gl, use_container_width=True, hide_index=True)

                # Metadados técnicos do anexo georreferenciado
                st.markdown("**📄 Dados Técnicos do Anexo Georreferenciado (vinculado à proposta):**")
                gd1, gd2, gd3 = st.columns([1.4, 1.2, 1.4])
                gd1.text_input(
                    "Finalidade da Demarcação",
                    key=preparar_widget("geo_finalidade"),
                    on_change=cb_sync_campo,
                    args=("geo_finalidade",),
                    placeholder="Ex.: Plantio / Reforma de Lavoura de Café",
                )
                gd2.text_input(
                    "Município / UF da Gleba",
                    key=preparar_widget("geo_municipio"),
                    on_change=cb_sync_campo,
                    args=("geo_municipio",),
                    placeholder="Ex.: Poços de Caldas - MG",
                )
                gd3.text_input(
                    "Responsável Técnico / Registro (opcional)",
                    key=preparar_widget("geo_responsavel_tecnico"),
                    on_change=cb_sync_campo,
                    args=("geo_responsavel_tecnico",),
                    placeholder="Ex.: Eng. Agr. Nome — CREA-MG ...",
                )
                st.text_input(
                    "Observação Técnica do Croqui / Memorial (opcional)",
                    key=preparar_widget("geo_observacao_tecnica"),
                    on_change=cb_sync_campo,
                    args=("geo_observacao_tecnica",),
                    placeholder="Ex.: Gleba conferida no CAR e demarcada em SIRGAS 2000.",
                )

                anexo_geo_atual = sincronizar_anexo_geo()
                cod_geo_atual = anexo_geo_atual.get("codigo_anexo") or "GEO-ANEXO"
                alq_mg_atual = area_total_ha / 4.84 if area_total_ha > 0 else 0.0
                alq_sp_atual = area_total_ha / 2.42 if area_total_ha > 0 else 0.0
                perim_total_atual = round(sum(float(g.get("perimetro_m") or 0.0) for g in glebas_salvas), 2)

                with st.container(border=True):
                    st.success(
                        f"📎 **Dossiê Georreferenciado Pronto ({cod_geo_atual}):** "
                        f"**{len(glebas_salvas)} gleba(s)** | **{area_total_ha:.4f} ha** "
                        f"({alq_mg_atual:.2f} alq. MG / {alq_sp_atual:.2f} alq. SP) | Perímetro: **{perim_total_atual:.2f} m**.".replace(".", ",")
                    )
                    d_geo_pdf = montar_dicionario_proposta()
                    nome_cli_kml = re.sub(r"[^A-Za-z0-9_-]+", "_", d_geo_pdf.get("cliente_nome") or "GLEBAS").strip("_") or "GLEBAS"
                    kml_export_bytes = gerar_kml_completo(
                        glebas_salvas,
                        camadas_car=camadas_car_salvas,
                        titulo_doc=f"{cod_geo_atual} — {d_geo_pdf.get('cliente_nome') or 'Regularize'}",
                    )
                    kmz_export_bytes = gerar_kmz_google_earth(
                        glebas_salvas,
                        camadas_car=camadas_car_salvas,
                        titulo_doc=f"{cod_geo_atual} — {d_geo_pdf.get('cliente_nome') or 'Regularize'}",
                    )
                    geojson_export_bytes = gerar_geojson_glebas(
                        glebas_salvas,
                        camadas_car=camadas_car_salvas,
                        numero_car=d_geo_pdf.get("numero_car") or "",
                        cliente_nome=d_geo_pdf.get("cliente_nome") or "",
                    )
                    excel_utm_bytes = gerar_excel_vertices_utm(glebas_salvas, dados_proposta=d_geo_pdf)
                    tem_poly_shp = any(g.get("tipo", "Polígono") == "Polígono" and len(g.get("coordenadas") or []) >= 3 for g in glebas_salvas)
                    shp_zip_bytes = (
                        gerar_shapefile_zip_sirgas2000(glebas_salvas, nome_base=f"{cod_geo_atual}_{nome_cli_kml}")
                        if tem_poly_shp
                        else b""
                    )

                    ex_r1 = st.columns(3)
                    pdf_croqui_bytes = None
                    if tem_permissao("gerar_pdf"):
                        pdf_croqui_bytes = gerar_pdf_bytes(
                            d_geo_pdf,
                            ["CROQUI GEORREFERENCIADO"],
                            empresa_cfg=EMPRESA_ATUAL,
                            taxa_cheia_cfg=TAXA_CHEIA_ATUAL,
                        )
                        ex_r1[0].download_button(
                            f"🖨️ Croqui & Memorial UTM ({cod_geo_atual}) — PDF",
                            data=pdf_croqui_bytes,
                            file_name=f"CROQUI_GEO_{cod_geo_atual}_{nome_cli_kml}.pdf",
                            mime="application/pdf",
                            type="primary",
                            use_container_width=True,
                        )
                    else:
                        ex_r1[0].caption("🔒 PDF restrito.")

                    if shp_zip_bytes:
                        ex_r1[1].download_button(
                            "🗺️ Shapefile SICOR / QGIS (.ZIP SIRGAS 2000)",
                            data=shp_zip_bytes,
                            file_name=f"SHAPEFILE_SIRGAS2000_{cod_geo_atual}_{nome_cli_kml}.zip",
                            mime="application/zip",
                            use_container_width=True,
                        )
                    else:
                        ex_r1[1].button("🗺️ Shapefile (.ZIP)", disabled=True, use_container_width=True)

                    ex_r1[2].download_button(
                        "📊 Planilha Vértices UTM (.XLSX)",
                        data=excel_utm_bytes,
                        file_name=f"VERTICES_UTM_{cod_geo_atual}_{nome_cli_kml}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        use_container_width=True,
                    )

                    ex_r2 = st.columns(3)
                    ex_r2[0].download_button(
                        f"🌍 Google Earth (.KML)",
                        data=kml_export_bytes,
                        file_name=f"{cod_geo_atual}_{nome_cli_kml}.kml",
                        mime="application/vnd.google-earth.kml+xml",
                        use_container_width=True,
                    )
                    ex_r2[1].download_button(
                        "📦 Google Earth Compacto (.KMZ)",
                        data=kmz_export_bytes,
                        file_name=f"{cod_geo_atual}_{nome_cli_kml}.kmz",
                        mime="application/vnd.google-earth.kmz",
                        use_container_width=True,
                    )
                    ex_r2[2].download_button(
                        "🌐 GeoJSON (Portais / Bancos)",
                        data=geojson_export_bytes,
                        file_name=f"{cod_geo_atual}_{nome_cli_kml}.geojson",
                        mime="application/geo+json",
                        use_container_width=True,
                    )
                    if pdf_croqui_bytes:
                        if st.toggle(f"👁️ Visualizar Croqui & Memorial ({cod_geo_atual}) na Tela (sem baixar)", key=f"tog_prev_croqui_a1_{cod_geo_atual}"):
                            renderizar_visualizador_pdf(pdf_croqui_bytes, titulo=f"Croqui & Memorial UTM ({cod_geo_atual})", altura=620)

                ga2, ga3 = st.columns([2.2, 1.3])
                op_rem_g = [f"{i + 1} — {g.get('nome', 'Gleba')}" for i, g in enumerate(glebas_salvas)]
                sel_rem_g = ga2.selectbox("Remover gleba:", [""] + op_rem_g, key="sel_remover_gleba_kml", label_visibility="collapsed")
                if ga3.button("🗑️ Remover Gleba Selecionada", use_container_width=True):
                    if sel_rem_g:
                        idx_rem = int(sel_rem_g.split(" — ", 1)[0]) - 1
                        nova_lista_g = [g for i, g in enumerate(glebas_salvas) if i != idx_rem]
                        st.session_state["glebas_kml"] = nova_lista_g
                        sincronizar_anexo_geo()
                        executar_salvamento_automatico(origem="edicao")
                        st.rerun()

        # Aplica eventuais marcações pendentes vindas do upload de documentos ANTES de instanciar os checkboxes
        for _chk_pend in st.session_state.pop("_pendentes_chk_widgets", []):
            st.session_state.setdefault("checklist_docs", {})[_chk_pend] = True
            st.session_state[f"_w_chk_{_chk_pend}"] = True

        # Checklist de Documentos
        st.markdown("#### ✅ Checklist de Documentos")
        chk = st.session_state.get("checklist_docs", {})
        ck1, ck2, ck3 = st.columns(3)
        with ck1:
            st.caption("**PROPONENTE**")
            for doc_nome in DOCS_PROPONENTE:
                chave = f"prop_{doc_nome}"
                wk = f"_w_chk_{chave}"
                if wk not in st.session_state:
                    st.session_state[wk] = bool(chk.get(chave, False))
                chk[chave] = st.checkbox(doc_nome, key=wk)
        with ck2:
            st.caption("**IMÓVEL**")
            for doc_nome in DOCS_IMOVEL:
                chave = f"imov_{doc_nome}"
                wk = f"_w_chk_{chave}"
                if wk not in st.session_state:
                    st.session_state[wk] = bool(chk.get(chave, False))
                chk[chave] = st.checkbox(doc_nome, key=wk)
            envio_raw = list(listas_cat["TIPO_ENVIO"])
            if st.session_state["tipo_envio_docs"]:
                envio_raw.append(st.session_state["tipo_envio_docs"])
            lista_envio = [""] + ordenar_alfabetico_ptbr(envio_raw)
            st.selectbox(
                "Tipo de Envio dos Documentos",
                lista_envio,
                key=preparar_widget_lista("tipo_envio_docs", lista_envio),
                on_change=cb_sync_campo,
                args=("tipo_envio_docs",),
            )
            st.text_input(
                "Data de Envio dos Docs",
                key=preparar_widget("data_envio_docs"),
                on_change=cb_sync_campo,
                args=("data_envio_docs",),
                placeholder=hoje_brasilia().strftime("%d/%m/%Y"),
                help="Na impressão e no envio dos PDFs, o sistema preenche automaticamente com a data do dia atual sem alterar a Data Inicial (Inclusão).",
            )
        with ck3:
            st.caption("**COOBRIGADOS**")
            for doc_nome in DOCS_COOBRIGADOS:
                chave = f"coob_{doc_nome}"
                wk = f"_w_chk_{chave}"
                if wk not in st.session_state:
                    st.session_state[wk] = bool(chk.get(chave, False))
                chk[chave] = st.checkbox(doc_nome, key=wk)
        st.session_state["checklist_docs"] = chk

        # Botão rápido de impressão do Checklist de Documentos (para entregar ao cliente no atendimento)
        if tem_permissao("gerar_pdf"):
            sincronizar_widgets_para_estado()
            d_chk_pdf = montar_dicionario_proposta()
            nome_arq_chk = re.sub(r"[^A-Za-z0-9_-]+", "_", d_chk_pdf["cliente_nome"] or "CLIENTE").strip("_")
            pdf_chk_bytes = gerar_pdf_bytes(d_chk_pdf, ["CHECKLIST DE DOCUMENTOS"], empresa_cfg=EMPRESA_ATUAL, taxa_cheia_cfg=TAXA_CHEIA_ATUAL)
            c_chk_btn, c_chk_vis, c_chk_info = st.columns([1.5, 1.1, 1.6])
            c_chk_btn.download_button(
                label="🖨️ Baixar Checklist (PDF)",
                data=pdf_chk_bytes,
                file_name=f"CHECKLIST_DOCUMENTOS_{nome_arq_chk}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
            ver_chk_pdf = c_chk_vis.toggle("👁️ Visualizar PDF", key="tog_prev_checklist_a1")
            c_chk_info.caption(
                "💡 Folha A4 P&B pronta para conferir na tela ou imprimir (mesmo em branco)."
            )
            if ver_chk_pdf:
                renderizar_visualizador_pdf(pdf_chk_bytes, titulo=f"Checklist de Documentos — {d_chk_pdf.get('cliente_nome') or 'Cliente'}", altura=620)

        # MARGEM CRÉDITO PESSOAL E AVALISTAS SEPARADOS
        st.divider()
        col_margem, col_aval = st.columns(2)

        with col_margem:
            st.markdown("#### 💳 Margem Crédito Pessoal e Consórcio")
            wk_mods = "_w_credito_modalidades"
            if wk_mods not in st.session_state:
                st.session_state[wk_mods] = [
                    m for m in (st.session_state.get("credito_modalidades") or [])
                    if m in TIPOS_CREDITO_PESSOAL_PADRAO
                ]
            st.multiselect(
                "Modalidade (marca com X no PDF — deixe vazio para marcar à mão na impressão)",
                options=ordenar_alfabetico_ptbr(TIPOS_CREDITO_PESSOAL_PADRAO),
                key=wk_mods,
                on_change=cb_sync_campo,
                args=("credito_modalidades",),
                placeholder="Selecione se desejar marcar automaticamente no PDF",
            )
            st.text_input(
                "Valor (R$)",
                key=preparar_widget_moeda("credito_valor"),
                on_change=cb_sync_campo,
                args=("credito_valor", False, True),
                placeholder="Ex.: R$ 1.200,00",
            )
            st.caption("**Consórcio:**")
            m3, m4 = st.columns(2)
            m3.text_input(
                "Valor da Parcela do Consórcio (R$)",
                key=preparar_widget_moeda("parcela_consorcio"),
                on_change=cb_sync_campo,
                args=("parcela_consorcio", False, True),
                placeholder="Ex.: R$ 850,00",
            )
            m4.number_input(
                "Quantidade de Parcelas do Consórcio",
                min_value=0,
                step=1,
                key=preparar_widget("num_parcelas_consorcio"),
                on_change=cb_sync_campo,
                args=("num_parcelas_consorcio",),
                placeholder="",
            )

        with col_aval:
            st.markdown("#### 🤝 Avalistas (Avalista e Cônjuge)")
            st.text_input("Nome Completo do Avalista", key=preparar_widget("avalista_nome"), on_change=cb_sync_campo, args=("avalista_nome",))
            st.text_input(
                "CPF (11 núm.) ou CNPJ (14 núm.) do Avalista",
                key=preparar_widget("avalista_cpf"),
                max_chars=18,
                placeholder="000.000.000-00 ou 00.000.000/0000-00",
                help="Aceita exclusivamente 11 números (CPF) ou 14 números (CNPJ).",
                on_change=cb_sync_campo,
                args=("avalista_cpf", True),
            )
            ok_av_ui, msg_av_ui, _ = validar_cpf_cnpj(st.session_state.get("_w_avalista_cpf", ""), permitir_vazio=True)
            if not ok_av_ui:
                st.error(f"❌ {msg_av_ui}")

            st.text_input("Nome Completo do Cônjuge do Avalista", key=preparar_widget("conjuge_avalista_nome"), on_change=cb_sync_campo, args=("conjuge_avalista_nome",))
            st.text_input(
                "CPF do Cônjuge do Avalista (11 números)",
                key=preparar_widget("conjuge_avalista_cpf"),
                max_chars=14,
                placeholder="000.000.000-00",
                help="Aceita exclusivamente 11 números (CPF).",
                on_change=cb_sync_campo,
                args=("conjuge_avalista_cpf", True, False, False, True),
            )
            ok_cj_ui, msg_cj_ui, _ = validar_cpf_cnpj(st.session_state.get("_w_conjuge_avalista_cpf", ""), permitir_vazio=True, somente_cpf=True)
            if not ok_cj_ui:
                st.error(f"❌ {msg_cj_ui}")

        # PARECER DA AGÊNCIA BANCÁRIA
        st.divider()
        st.markdown("#### 🏦 Parecer da Agência Bancária")
        st.text_area(
            "Observações / Parecer da Agência (opcional — deixe em branco para preencher à mão no documento impresso):",
            key=preparar_widget("parecer_agencia"),
            on_change=cb_sync_campo,
            args=("parecer_agencia",),
            height=75,
        )

        # OBSERVAÇÃO INTERNA DA EQUIPE (NÃO IMPRESSA NOS PDFs!)
        st.divider()
        st.markdown("#### 📝 Observações Internas da Equipe (NÃO sai na impressão)")
        st.text_area(
            "Anotações internas de acompanhamento, pendências ou recados entre a equipe (uso exclusivo no sistema — nunca é impresso em nenhum PDF):",
            key=preparar_widget("observacoes_internas"),
            on_change=cb_sync_campo,
            args=("observacoes_internas",),
            height=85,
            placeholder="Ex.: Cliente ficou de enviar CCIR atualizado na quinta-feira; gerente solicitou reforço de garantia...",
        )


    else:
        st.session_state["_subaba_a1"] = "docs"
        st.subheader("📎 Documentos Anexados & Análise de Enquadramento (Crédito Rural / Bancos)")
        st.caption(
            "Envie **vários documentos de uma vez** (em lote único ou separados por categoria) e rode a **Análise por IA (Gemini)** "
            "para verificar os arquivos e alterar automaticamente o status de **PENDENTE** para **APROVADO**."
        )

        if st.session_state.get("_msg_doc_acao"):
            tp_md, tx_md = st.session_state["_msg_doc_acao"]
            if tp_md == "ok":
                st.success(tx_md)
            elif tp_md == "warn":
                st.warning(tx_md)
            else:
                st.error(tx_md)
            st.session_state["_msg_doc_acao"] = None

        info_car_auto = st.session_state.pop("_ultimo_car_auto_puxado", None)
        if isinstance(info_car_auto, dict) and info_car_auto.get("numero_car"):
            cod_ca = info_car_auto["numero_car"]
            meta_ca = info_car_auto.get("meta") or {}
            if info_car_auto.get("ok_sicar"):
                area_ca = f"{float(meta_ca.get('area_car_ha') or 0.0):.4f}".replace(".", ",")
                mun_ca = meta_ca.get("municipio_uf") or "—"
                st_ca = meta_ca.get("status_car") or "ATIVO"
                acao_ca = (
                    "O perímetro oficial foi anexado automaticamente às glebas e o Croqui/KML já estão prontos na aba **📝 Dados da Proposta & Cliente → 🛰️ Demarcação Georreferenciada**!"
                    if info_car_auto.get("anexado_auto")
                    else "O perímetro oficial do CAR já está carregado na aba **📝 Dados da Proposta & Cliente → 🛰️ Demarcação Georreferenciada** para adicionar ou substituir as glebas."
                )
                st.success(
                    f"🛰️ **CAR Puxado Automaticamente para Georreferenciamento (`{cod_ca}`):**  \n"
                    f"Município: **{mun_ca}** | Área Oficial CAR: **{area_ca} ha** | Situação: **{st_ca}**.  \n"
                    f"{acao_ca}"
                )
            else:
                st.info(
                    f"🛰️ **Nº do CAR `{cod_ca}` puxado automaticamente para a Demarcação Georreferenciada!**  \n"
                    f"{info_car_auto.get('mensagem') or 'Abra a aba Dados da Proposta & Cliente -> Demarcação Georreferenciada para consultar ou importar o Shapefile.'}"
                )

        pid_doc_atual = st.session_state.get("proposta_id_edicao")
        d_prop_analise = montar_dicionario_proposta()
        docs_anexados_atual = listar_documentos_proposta_db(pid_doc_atual, incluir_bytes=False) if pid_doc_atual else []
        api_key_gem = obter_chave_api_gemini()

        # --------------------------------------------------------------------
        # A. ADICIONAR VÁRIOS DOCUMENTOS POR VEZ (POR CATEGORIA + AUTO-IDENTIFICAÇÃO)
        # --------------------------------------------------------------------
        with st.container(border=True):
            st.markdown("#### 📤 Adicionar Documentos (Salvamento Rápido em Lote + Identificação Automática)")
            if not pid_doc_atual:
                st.info(
                    "💡 Para vincular arquivos à proposta, preencha o **Nome** e o **CPF/CNPJ real** na aba "
                    "**📝 Dados da Proposta & Cliente** e clique abaixo para salvar o cadastro inicial."
                )
                if tem_permissao("criar_editar_proposta"):
                    if st.button("💾 Salvar Proposta Agora para Liberar Anexos", type="primary", key="btn_salvar_antes_doc"):
                        st.session_state["_subaba_a1"] = "docs"
                        pid_novo_d = salvar_tudo_no_banco(silencioso=False)
                        if pid_novo_d:
                            st.session_state["_subaba_a1"] = "docs"
                            st.session_state["_msg_doc_acao"] = ("ok", f"✅ Proposta #{pid_novo_d} salva! Agora você já pode anexar vários documentos de uma vez.")
                            st.rerun()
            elif not tem_permissao("criar_editar_proposta"):
                st.caption("🔒 Seu perfil é Somente Consulta (você pode baixar documentos e consultar as análises abaixo).")
            else:
                if st.session_state.get("_subaba_upload_a1") not in ("lote", "categorias"):
                    st.session_state["_subaba_upload_a1"] = "lote"
                modo_up_atual = st.session_state["_subaba_upload_a1"]

                cu_m1, cu_m2 = st.columns(2, gap="small")
                if cu_m1.button(
                    "⚡ Envio Rápido em Lote (Sistema Identifica Tudo)",
                    key="btn_modo_up_lote",
                    type="primary" if modo_up_atual == "lote" else "secondary",
                    use_container_width=True,
                ):
                    st.session_state["_subaba_upload_a1"] = "lote"
                    st.session_state["_subaba_a1"] = "docs"
                    st.rerun()
                if cu_m2.button(
                    "🗂️ Separado por Categorias (4 Blocos)",
                    key="btn_modo_up_cats",
                    type="primary" if modo_up_atual == "categorias" else "secondary",
                    use_container_width=True,
                ):
                    st.session_state["_subaba_upload_a1"] = "categorias"
                    st.session_state["_subaba_a1"] = "docs"
                    st.rerun()

                todos_tipos_ord = ordenar_alfabetico_ptbr(list(CATALOGO_DOCS_ANEXOS.keys()))

                # --- MODO 1: ENVIO RÁPIDO EM LOTE (MISTURADO -> SISTEMA IDENTIFICA CATEGORIA + TIPO) ---
                if modo_up_atual == "lote":
                    lote_nonce = int(st.session_state.get("_upload_lote_nonce", 0))
                    arqs_lote = st.file_uploader(
                        "Arraste ou selecione VÁRIOS arquivos de uma vez (CAR, CAF, CNH, Matrícula, ITR, CCIR, Endereço, Orçamento, etc.):",
                        type=["pdf", "jpg", "jpeg", "png", "webp"],
                        accept_multiple_files=True,
                        key=f"up_lote_geral_{pid_doc_atual}_{lote_nonce}",
                    )
                    if arqs_lote:
                        st.caption(f"🔎 **{len(arqs_lote)} arquivo(s) selecionado(s)** — o sistema identificou automaticamente a categoria e o tipo de cada um (você pode ajustar se precisar):")
                        itens_revisados_lote = []
                        for idx_f, arq_f in enumerate(arqs_lote):
                            raw_f = arq_f.getvalue()
                            mime_f = getattr(arq_f, "type", "")
                            det = identificar_documento_automatico(arq_f.name, mime_f, raw_f, categoria_forcada=None)
                            tipo_det = det["tipo_documento"]
                            cat_det = det["categoria"]
                            rot_cat_det = ROTULOS_CATEGORIAS_DOCS.get(cat_det, cat_det)
                            conf_badge = "🟢" if det["confianca"] == "ALTA" else ("🟡" if det["confianca"] == "MÉDIA" else "⚪")

                            c_f1, c_f2, c_f3 = st.columns([1.8, 1.3, 1.9])
                            tam_f_kb = max(1, int(round(len(raw_f) / 1024.0)))
                            c_f1.markdown(f"{conf_badge} **{arq_f.name}** ({tam_f_kb} KB)  \n*Detectado por: {det['origem']}*")
                            c_f2.caption(f"Categoria:  \n**{rot_cat_det}**")
                            idx_t_default = todos_tipos_ord.index(tipo_det) if tipo_det in todos_tipos_ord else 0
                            tipo_escolhido_f = c_f3.selectbox(
                                f"Tipo #{idx_f + 1}",
                                options=todos_tipos_ord,
                                index=idx_t_default,
                                key=f"sel_lote_tipo_{pid_doc_atual}_{lote_nonce}_{idx_f}_{arq_f.name}",
                                label_visibility="collapsed",
                            )
                            itens_revisados_lote.append({
                                "tipo_documento": tipo_escolhido_f,
                                "categoria": (CATALOGO_DOCS_ANEXOS.get(tipo_escolhido_f) or {}).get("categoria") or cat_det,
                                "nome_arquivo": arq_f.name,
                                "mime_type": mime_f,
                                "raw_bytes": raw_f,
                                "observacao": "",
                            })

                        op_ia_lote = False
                        if api_key_gem:
                            op_ia_lote = st.checkbox(
                                "🤖 Também rodar análise da IA (Gemini) logo após salvar para aprovar automaticamente",
                                value=False,
                                key=f"chk_ia_apos_lote_{lote_nonce}",
                            )

                        if st.button(
                            f"⚡ Salvar Todos os {len(itens_revisados_lote)} Documentos Agora",
                            type="primary",
                            use_container_width=True,
                            key=f"btn_salvar_lote_geral_{lote_nonce}",
                        ):
                            st.session_state["_subaba_a1"] = "docs"
                            with st.spinner(f"Salvando {len(itens_revisados_lote)} documento(s) em lote..."):
                                ids_salvos, errs_lote = salvar_lote_documentos_proposta_db(pid_doc_atual, itens_revisados_lote)

                            cnt_ap_l = 0
                            if ids_salvos and op_ia_lote and api_key_gem:
                                prog_l = st.progress(0.0, text="Analisando documentos salvos com IA Gemini...")
                                for i_id, did_new in enumerate(ids_salvos, start=1):
                                    prog_l.progress(i_id / len(ids_salvos), text=f"Analisando com IA ({i_id}/{len(ids_salvos)})...")
                                    dfull = obter_documento_completo_db(did_new)
                                    if dfull:
                                        ok_i, res_i, _ = analisar_documento_gemini(dfull, d_prop_analise, api_key_gem)
                                        if ok_i and res_i:
                                            atualizar_analise_documento_db(did_new, res_i["status"], analise_ia_dict=res_i)
                                            if res_i["status"] == "APROVADO":
                                                cnt_ap_l += 1
                                    if i_id < len(ids_salvos):
                                        time.sleep(1.2)
                                prog_l.empty()

                            st.session_state["_upload_lote_nonce"] = lote_nonce + 1
                            st.session_state["_subaba_a1"] = "docs"
                            extra_ia_txt = f" ({cnt_ap_l} aprovado(s) pela IA!)" if (op_ia_lote and ids_salvos) else ""
                            if ids_salvos and not errs_lote:
                                st.session_state["_msg_doc_acao"] = (
                                    "ok",
                                    f"⚡ {len(ids_salvos)} documento(s) salvo(s) com sucesso em lote{extra_ia_txt} e marcado(s) automaticamente no Checklist!",
                                )
                                st.rerun()
                            elif ids_salvos:
                                st.session_state["_msg_doc_acao"] = (
                                    "warn",
                                    f"⚠️ {len(ids_salvos)} documento(s) salvo(s){extra_ia_txt}, mas houve aviso em: " + "; ".join(errs_lote),
                                )
                                st.rerun()
                            else:
                                st.error("❌ Não foi possível salvar: " + "; ".join(errs_lote))

                # --- MODO 2: SEPARADO POR CATEGORIAS (4 BLOCOS DEDICADOS + AUTO-IDENTIFICAÇÃO) ---
                else:
                    st.caption(
                        "Arraste os arquivos diretamente na caixa da respectiva categoria abaixo — o sistema identifica "
                        "automaticamente o tipo exato dentro de cada categoria e salva tudo junto com 1 clique."
                    )
                    cats_nonce = int(st.session_state.get("_upload_cats_nonce", 0))
                    blocos_cats = [
                        ("PROPONENTE", "👤 1. Proponente (CNH, CAF/DAP, Endereço, IRPF, NF, Orçamento, Contrato)"),
                        ("IMOVEL", "🏡 2. Imóvel Rural (CAR, ITR, CCIR, Certidão de Inteiro Teor)"),
                        ("COOBRIGADOS", "🤝 3. Coobrigados / Avalistas (CNH, Casamento, Endereço)"),
                        ("OPERACAO_BANCO", "🏦 4. Operação / Exigências Bancárias (CND, Balanço, Solo, Projeto, SCR)"),
                    ]
                    itens_por_categorias = []

                    row_c1 = st.columns(2)
                    row_c2 = st.columns(2)
                    pares_cols = [row_c1[0], row_c1[1], row_c2[0], row_c2[1]]

                    for idx_b, (cat_cod, titulo_cat) in enumerate(blocos_cats):
                        with pares_cols[idx_b]:
                            with st.container(border=True):
                                st.markdown(f"**{titulo_cat}**")
                                arqs_cat = st.file_uploader(
                                    f"Arquivos de {cat_cod}",
                                    type=["pdf", "jpg", "jpeg", "png", "webp"],
                                    accept_multiple_files=True,
                                    key=f"up_cat_{cat_cod}_{pid_doc_atual}_{cats_nonce}",
                                    label_visibility="collapsed",
                                )
                                if arqs_cat:
                                    tipos_desta_cat = ordenar_alfabetico_ptbr([
                                        k for k, v in CATALOGO_DOCS_ANEXOS.items()
                                        if v.get("categoria") == cat_cod or (cat_cod == "OPERACAO_BANCO" and v.get("categoria") == "OUTROS")
                                    ])
                                    for i_ac, arq_c in enumerate(arqs_cat):
                                        raw_c = arq_c.getvalue()
                                        mime_c = getattr(arq_c, "type", "")
                                        det_c = identificar_documento_automatico(arq_c.name, mime_c, raw_c, categoria_forcada=cat_cod)
                                        t_det_c = det_c["tipo_documento"]
                                        idx_tc = tipos_desta_cat.index(t_det_c) if t_det_c in tipos_desta_cat else 0
                                        t_esc_c = st.selectbox(
                                            f"📄 {arq_c.name}",
                                            options=tipos_desta_cat,
                                            index=idx_tc,
                                            key=f"sel_cat_{cat_cod}_{pid_doc_atual}_{cats_nonce}_{i_ac}_{arq_c.name}",
                                        )
                                        itens_por_categorias.append({
                                            "tipo_documento": t_esc_c,
                                            "categoria": (CATALOGO_DOCS_ANEXOS.get(t_esc_c) or {}).get("categoria") or cat_cod,
                                            "nome_arquivo": arq_c.name,
                                            "mime_type": mime_c,
                                            "raw_bytes": raw_c,
                                            "observacao": "",
                                        })

                    if itens_por_categorias:
                        op_ia_cats = False
                        if api_key_gem:
                            op_ia_cats = st.checkbox(
                                "🤖 Também rodar análise da IA (Gemini) logo após salvar para aprovar automaticamente",
                                value=False,
                                key=f"chk_ia_apos_cats_{cats_nonce}",
                            )

                        if st.button(
                            f"💾 Salvar Todos os {len(itens_por_categorias)} Documentos das Categorias",
                            type="primary",
                            use_container_width=True,
                            key=f"btn_salvar_todas_cats_{cats_nonce}",
                        ):
                            st.session_state["_subaba_a1"] = "docs"
                            with st.spinner(f"Salvando {len(itens_por_categorias)} documento(s) por categoria..."):
                                ids_c, errs_c = salvar_lote_documentos_proposta_db(pid_doc_atual, itens_por_categorias)

                            cnt_ap_c = 0
                            if ids_c and op_ia_cats and api_key_gem:
                                prog_ct = st.progress(0.0, text="Analisando documentos salvos com IA Gemini...")
                                for i_id, did_new in enumerate(ids_c, start=1):
                                    prog_ct.progress(i_id / len(ids_c), text=f"Analisando com IA ({i_id}/{len(ids_c)})...")
                                    dfull = obter_documento_completo_db(did_new)
                                    if dfull:
                                        ok_i, res_i, _ = analisar_documento_gemini(dfull, d_prop_analise, api_key_gem)
                                        if ok_i and res_i:
                                            atualizar_analise_documento_db(did_new, res_i["status"], analise_ia_dict=res_i)
                                            if res_i["status"] == "APROVADO":
                                                cnt_ap_c += 1
                                    if i_id < len(ids_c):
                                        time.sleep(1.2)
                                prog_ct.empty()

                            st.session_state["_upload_cats_nonce"] = cats_nonce + 1
                            st.session_state["_subaba_a1"] = "docs"
                            extra_ia_c = f" ({cnt_ap_c} aprovado(s) pela IA!)" if (op_ia_cats and ids_c) else ""
                            if ids_c and not errs_c:
                                st.session_state["_msg_doc_acao"] = (
                                    "ok",
                                    f"✅ {len(ids_c)} documento(s) salvo(s) nas respectivas categorias{extra_ia_c} e marcado(s) automaticamente no Checklist!",
                                )
                                st.rerun()
                            elif ids_c:
                                st.session_state["_msg_doc_acao"] = (
                                    "warn",
                                    f"⚠️ {len(ids_c)} documento(s) salvo(s){extra_ia_c}, mas houve aviso em: " + "; ".join(errs_c),
                                )
                                st.rerun()
                            else:
                                st.error("❌ Não foi possível salvar: " + "; ".join(errs_c))

        # --------------------------------------------------------------------
        # A2. CONSULTA & RELATÓRIO AGRO BRASIL + SUSTENTÁVEL (MAPA / PLANO SAFRA)
        # --------------------------------------------------------------------
        docs_rasoe = [
            dx for dx in docs_anexados_atual
            if str(dx.get("tipo_documento") or "") == "Relatório Agro Brasil + Sustentável (RASOE)"
        ]
        rot_exp_abs = (
            f"🌱 Agro Brasil + Sustentável (MAPA) — {len(docs_rasoe)} relatório(s) RASOE anexado(s)"
            if docs_rasoe
            else "🌱 Agro Brasil + Sustentável (MAPA) — Consulta, Representantes & Correções"
        )
        with st.expander(rot_exp_abs, expanded=bool(docs_rasoe)):
            st.caption(
                "A plataforma oficial **Agro Brasil + Sustentável** (`agrobrasil.agricultura.gov.br`) exige login via **GOV.BR**. "
                "Para consultar sem precisar da senha do cliente, peça para ele cadastrar o CPF de alguém da equipe Regularize em **Meus Representantes**."
            )

            # Tenta obter o CAR da proposta (ou extrai automaticamente do PDF CAR anexado)
            car_abs_exib = str(st.session_state.get("numero_car") or "").strip()
            if not car_abs_exib and pid_doc_atual:
                for dc_item in docs_anexados_atual:
                    if dc_item.get("tipo_documento") == "CAR" and str(dc_item.get("mime_type") or "") == "application/pdf":
                        df_car_abs = obter_documento_completo_db(dc_item["id"])
                        if df_car_abs:
                            car_abs_exib = extrair_numero_car_de_texto_ou_pdf(
                                df_car_abs["conteudo_bytes"],
                                nome_arquivo=dc_item.get("nome_arquivo") or "",
                            )
                            if car_abs_exib:
                                break

            ab1, ab2, ab3 = st.columns([1.8, 1.3, 1.2])
            ab1.text_input(
                "Nº Recibo CAR da Proposta (para colar no portal MAPA):",
                value=car_abs_exib or "Não informado (preencha ou anexe o CAR)",
                disabled=True,
                key=f"txt_car_abs_view_{pid_doc_atual or 0}_{car_abs_exib}",
            )
            ab2.text_input(
                "CPF/CNPJ do Titular (Produtor):",
                value=fmt_doc(d_prop_analise.get("cliente_cpf")) or "Não informado",
                disabled=True,
                key=f"txt_cpf_abs_view_{pid_doc_atual or 0}",
            )
            ab3.write("")
            ab3.write("")
            ab3.link_button(
                "🌐 Abrir Agro Brasil + Sustentável",
                "https://agrobrasil.agricultura.gov.br/",
                use_container_width=True,
            )

            # Passo a passo de cadastro de representantes + Gerador de mensagem WhatsApp para o produtor
            tab_abs_wpp, tab_abs_guia, tab_abs_corr = st.tabs([
                "📲 Mensagem WhatsApp p/ Produtor (Gov.br / Representante)",
                "📋 Passo a Passo: Cadastrar Representantes",
                "🛠️ Guia de Correções por Órgão (Se Reprovado)",
            ])

            with tab_abs_wpp:
                modelo_msg_abs = st.radio(
                    "Modelo de mensagem para o cliente:",
                    options=[
                        "🔐 Solicitar Senha Gov.br (Completa — Segurança & LGPD)",
                        "🔐 Solicitar Senha Gov.br (Curta — Direta p/ Celular)",
                        "👤 Autorizar Representante (Sem Senha)",
                    ],
                    horizontal=True,
                    key="rad_modelo_msg_wpp_abs",
                )
                if modelo_msg_abs == "👤 Autorizar Representante (Sem Senha)":
                    rw1, rw2 = st.columns([1.2, 1.8])
                    cpf_rep_abs = rw1.text_input(
                        "CPF do Representante Regularize (opcional):",
                        key="txt_cpf_rep_regularize_abs",
                        placeholder="000.000.000-00",
                    )
                    nome_rep_abs = rw2.text_input(
                        "Nome do Representante Regularize (opcional):",
                        value=st.session_state.get("usuario_nome") or "",
                        key="txt_nome_rep_regularize_abs",
                    )
                    msg_wpp_abs = gerar_mensagem_whatsapp_representante_abs(
                        d_prop_analise,
                        cpf_rep=cpf_rep_abs,
                        nome_rep=nome_rep_abs,
                    )
                else:
                    nome_rep_abs = st.text_input(
                        "Nome do Atendente / Representante Regularize:",
                        value=st.session_state.get("usuario_nome") or "",
                        key="txt_nome_rep_regularize_abs",
                    )
                    tipo_mod_gov = "curta" if "Curta" in modelo_msg_abs else "completa"
                    msg_wpp_abs = gerar_mensagem_whatsapp_senha_gov_abs(
                        d_prop_analise,
                        nome_rep=nome_rep_abs,
                        modelo=tipo_mod_gov,
                    )
                st.caption("Clique no ícone de copiar no canto superior direito da caixa abaixo e envie no WhatsApp Business do cliente:")
                st.code(msg_wpp_abs, language="text")
                if modelo_msg_abs != "👤 Autorizar Representante (Sem Senha)":
                    with st.expander("🎙️ Roteiro curto de áudio (~15s) para enviar junto no WhatsApp", expanded=False):
                        st.caption("Ler/gravar este áudio rápido logo após o texto costuma aumentar a confiança do produtor:")
                        st.code(gerar_roteiro_audio_gov_abs(d_prop_analise, nome_rep=nome_rep_abs), language="text")

            with tab_abs_guia:
                st.markdown(
                    "**Etapa 1 — O Produtor Rural autoriza a Regularize (faz uma única vez):**  \n"
                    "1. O produtor acessa **`https://agrobrasil.agricultura.gov.br/`** e clica em **Entrar com gov.br** (com o CPF e senha Gov.br dele).  \n"
                    "2. No menu da plataforma, acessa **Meus Representantes**.  \n"
                    "3. Clica em **Cadastrar / Adicionar Representante**, digita o **CPF da pessoa da equipe Regularize** e confirma a autorização. *(O produtor pode consultar ou revogar esse acesso a qualquer momento).*  \n\n"
                    "**Etapa 2 — A Equipe Regularize realiza a consulta e emite o relatório:**  \n"
                    "1. Você entra em **`https://agrobrasil.agricultura.gov.br/`** usando o **seu próprio GOV.BR**.  \n"
                    "2. Seleciona o perfil/titular representado (o produtor que acabou de autorizar).  \n"
                    "3. Acessa **Qualificação Socioambiental do Estabelecimento Rural** e **Habilitar Elegibilidade à Redução de Taxa de Juros no Plano Safra** (ou **Analisar Área de Produção para Exportação**).  \n"
                    "4. Baixa o **Relatório Socioambiental (RASOE)** em PDF em **Meus Relatórios Socioambientais** e anexa no painel de documentos acima (o sistema identifica automaticamente e a IA lê o resultado)."
                )

            with tab_abs_corr:
                st.markdown(
                    "O portal **Agro Brasil + Sustentável** apenas consolida bases federais — **as correções são feitas no órgão de origem** e depois basta reemitir o relatório:  \n"
                    "- **CAR Pendente, Suspenso, Cancelado ou com sobreposição:** retificar o polígono/matrícula no **SICAR / SEMAD-MG** até voltar a **ATIVO**.  \n"
                    "- **Desmatamento / Supressão (PRODES/INPE):** conferir se houve erro de perímetro (retificar CAR) ou vincular **ASV / autorização** ou adesão ao **PRA (SEMAD-MG)**.  \n"
                    "- **Embargo Ambiental:** levantar Auto de Infração e protocolar regularização/desembargo no **IBAMA / ICMBio / SEMAD-MG**.  \n"
                    "- **Sobreposição com Terra Indígena, UC ou Assentamento:** ajustar vértices no **CAR** ou sanear no **INCRA (SIGEF)**.  \n"
                    "- **Restrição Trabalhista:** regularizar pendências junto ao **Ministério do Trabalho e Emprego (MTE)**.  \n"
                    "- **Divergência de CPF/CNPJ, titularidade ou área:** atualizar cadastro na **Receita Federal (CIB/ITR)** e no **INCRA (CCIR)**."
                )

            # Se já houver Relatório Agro Brasil + Sustentável (RASOE) anexado, exibe diagnóstico e plano de correção
            if docs_rasoe:
                st.divider()
                st.markdown("**📄 Diagnóstico dos Relatórios Agro Brasil + Sustentável (RASOE) Anexados:**")
                for dr_abs in docs_rasoe:
                    ia_abs = dr_abs.get("analise_ia") if isinstance(dr_abs.get("analise_ia"), dict) else {}
                    st_abs = str(dr_abs.get("status_analise") or "PENDENTE").upper()
                    pends_abs = list(ia_abs.get("pendencias") or [])
                    if st_abs == "APROVADO":
                        st.success(f"🟢 **{dr_abs['nome_arquivo']}** — APROVADO / CONFORME no Agro Brasil + Sustentável.")
                    elif st_abs == "REPROVADO":
                        st.error(f"🔴 **{dr_abs['nome_arquivo']}** — REPROVADO / COM IMPEDIMENTOS no Agro Brasil + Sustentável.")
                    elif st_abs == "ALERTA":
                        st.warning(f"🟡 **{dr_abs['nome_arquivo']}** — COM PONTOS DE ATENÇÃO no Agro Brasil + Sustentável.")
                    else:
                        st.info(f"⚪ **{dr_abs['nome_arquivo']}** — Anexado (clique em **🤖 Analisar Pendentes (IA)** abaixo para extrair automaticamente o diagnóstico e o plano de correção).")

                    if ia_abs.get("resumo"):
                        st.caption(ia_abs["resumo"])

                    if pends_abs:
                        planos_c = mapear_plano_correcao_abs(pends_abs)
                        if planos_c:
                            st.markdown("**🛠️ Plano Técnico de Correção Sugerido:**")
                            for pl_item in planos_c:
                                st.markdown(
                                    f"- **Pendência:** {pl_item['pendencia']}  \n"
                                    f"  **Órgão:** `{pl_item['orgao']}` → **Como corrigir:** {pl_item['acao']}"
                                )

        # --------------------------------------------------------------------
        # B. MOTOR DE ENQUADRAMENTO (MCR 2026/2027) & CONFORMIDADE BANCÁRIA
        # --------------------------------------------------------------------
        todos_bancos_docs = obter_todos_bancos_proposta(d_prop_analise)
        if len(todos_bancos_docs) > 1:
            op_conf_bancos = ["TODOS OS BANCOS (EXIGÊNCIAS UNIFICADAS)"] + [
                f"{idx_tb}º — {tb['banco']}" + (f" ({tb['municipio']})" if tb.get("municipio") else "")
                for idx_tb, tb in enumerate(todos_bancos_docs, start=1)
            ]
            esc_conf_banco = st.selectbox(
                f"🏦 Proposta Multibanco ({len(todos_bancos_docs)} instituições) — Conferir exigências documentais para:",
                options=op_conf_bancos,
                index=0,
                key="sel_conferencia_multibanco_docs",
            )
            if esc_conf_banco == op_conf_bancos[0]:
                resultado_regras = avaliar_enquadramento_multibanco(d_prop_analise, docs_anexados_atual, todos_bancos_docs)
            else:
                idx_esc_b = op_conf_bancos.index(esc_conf_banco) - 1
                b_sel_conf = todos_bancos_docs[idx_esc_b]
                d_prop_b_conf = dict(d_prop_analise)
                d_prop_b_conf["banco_destino"] = b_sel_conf["banco"]
                d_prop_b_conf["banco_municipio"] = b_sel_conf.get("municipio") or d_prop_analise.get("banco_municipio", "")
                resultado_regras = avaliar_enquadramento_e_banco(d_prop_b_conf, docs_anexados_atual)
        else:
            resultado_regras = avaliar_enquadramento_e_banco(d_prop_analise, docs_anexados_atual)
        analise_salva_prop = d_prop_analise.get("analise_enquadramento") if isinstance(d_prop_analise.get("analise_enquadramento"), dict) else {}
        parecer_ia_salvo = analise_salva_prop.get("parecer_ia") if isinstance(analise_salva_prop.get("parecer_ia"), dict) else {}

        st.divider()
        st.markdown("#### 🌾 Verificação de Enquadramento (Crédito Rural — MCR 2026/2027) & Conformidade Bancária")

        mk1, mk2, mk3, mk4 = st.columns(4)
        mk1.metric("Status Geral", resultado_regras["status_geral"])
        mk2.metric("Enquadramento MCR", resultado_regras["faixa_mcr_recomendada"])
        mk3.metric("Compatibilidade Linha", resultado_regras["compatibilidade_linha"])
        mk4.metric(
            "Prontidão p/ Banco",
            f"{resultado_regras['score_prontidao']}%",
            delta=f"{resultado_regras['total_anexados_exigidos']}/{resultado_regras['total_exigidos_banco']} obrig. anexados",
        )

        if resultado_regras.get("resumo_mcr"):
            pct_ag_str = f" | **Receita Agropecuária:** {resultado_regras['pct_agro']:.1f}%".replace(".", ",") if resultado_regras.get("pct_agro") is not None else ""
            st.info(
                f"📘 **Critério MCR ({resultado_regras['faixa_mcr_recomendada']}):** {resultado_regras['resumo_mcr']}  \n"
                f"**Taxas de Referência (Plano Safra 2026/2027):** {resultado_regras['taxas_referencia']}{pct_ag_str}"
            )

        for al_e in resultado_regras.get("alertas_enquadramento") or []:
            st.error(f"🚨 **Enquadramento:** {al_e}")
        for bl_b in resultado_regras.get("bloqueantes") or []:
            st.error(f"⛔ **Bloqueio Documental:** {bl_b}")
        for rec_e in resultado_regras.get("recomendacoes") or []:
            st.warning(f"💡 **Recomendação Técnica:** {rec_e}")

        st.markdown(f"**🏦 Matriz de Exigências — {resultado_regras['banco_exibicao']}**")
        df_conf_b = pd.DataFrame([
            {
                "Documento Exigido": it["documento"],
                "Categoria": it["categoria"],
                "Arquivos": it["arquivos"],
                "Situação": it["situacao"],
                "Validade / Conferência Bancária": it["detalhe"],
            }
            for it in resultado_regras["itens_conformidade"]
        ])
        st.dataframe(df_conf_b, use_container_width=True, hide_index=True)

        if resultado_regras.get("observacoes_banco"):
            with st.expander(f"📋 Regras e Solicitações Específicas de {resultado_regras['banco_exibicao']}", expanded=False):
                for obs_b in resultado_regras["observacoes_banco"]:
                    st.markdown(f"- {obs_b}")

        # Botões de Ação (Análise IA, Parecer Consolidado IA, PDF e ZIP)
        qtd_pendentes_ia = sum(1 for dx in docs_anexados_atual if str(dx.get("status_analise") or "").upper() == "PENDENTE")
        rot_btn_ia = f"🤖 Analisar Pendentes (IA) [{qtd_pendentes_ia}]" if qtd_pendentes_ia else "🤖 Reanalisar Todos (IA)"

        ac1, ac2, ac3, ac4 = st.columns([1.3, 1.3, 1.0, 1.0])

        if ac1.button(
            rot_btn_ia,
            type="primary",
            disabled=(not pid_doc_atual) or (not docs_anexados_atual) or (not tem_permissao("criar_editar_proposta")),
            use_container_width=True,
            help="Envia todos os documentos PENDENTES para análise visual da IA Gemini e altera automaticamente o status de PENDENTE para APROVADO nos documentos corretos.",
        ):
            st.session_state["_subaba_a1"] = "docs"
            if not api_key_gem:
                st.error("🔑 Chave da API Gemini não configurada. Adicione `GEMINI_API_KEY` nos Secrets do Streamlit ou configure na Aba 7 (Admin Master).")
            else:
                pendentes = [dx for dx in docs_anexados_atual if str(dx.get("status_analise") or "").upper() == "PENDENTE"]
                alvos = pendentes if pendentes else docs_anexados_atual
                prog = st.progress(0.0, text="Iniciando análise dos documentos com IA Gemini...")
                oks_ia, errs_ia = 0, []
                cnt_aprov, cnt_alerta, cnt_reprov = 0, 0, 0
                for idx_a, d_meta in enumerate(alvos, start=1):
                    prog.progress(idx_a / max(len(alvos), 1), text=f"Analisando com IA ({idx_a}/{len(alvos)}): {d_meta['tipo_documento']} — {d_meta['nome_arquivo']}...")
                    doc_full = obter_documento_completo_db(d_meta["id"])
                    if not doc_full:
                        continue
                    ok_ia, res_ia, err_ia = analisar_documento_gemini(doc_full, d_prop_analise, api_key_gem)
                    if ok_ia and res_ia:
                        st_novo = res_ia["status"]
                        atualizar_analise_documento_db(d_meta["id"], st_novo, analise_ia_dict=res_ia)
                        oks_ia += 1
                        if st_novo == "APROVADO":
                            cnt_aprov += 1
                        elif st_novo == "REPROVADO":
                            cnt_reprov += 1
                        else:
                            cnt_alerta += 1
                    else:
                        errs_ia.append(f"{d_meta['nome_arquivo']}: {err_ia}")
                    if idx_a < len(alvos):
                        time.sleep(1.2)
                prog.empty()
                st.session_state["_subaba_a1"] = "docs"
                resumo_st = f"🟢 {cnt_aprov} aprovado(s)" + (f" | 🟡 {cnt_alerta} alerta(s)" if cnt_alerta else "") + (f" | 🔴 {cnt_reprov} reprovado(s)" if cnt_reprov else "")
                if oks_ia and not errs_ia:
                    st.session_state["_msg_doc_acao"] = ("ok", f"🤖 {oks_ia} documento(s) analisado(s) pela IA! Status atualizados: {resumo_st}.")
                elif oks_ia:
                    st.session_state["_msg_doc_acao"] = ("warn", f"⚠️ {oks_ia} documento(s) analisado(s) ({resumo_st}), mas houve aviso em: " + " | ".join(errs_ia[:2]))
                else:
                    st.session_state["_msg_doc_acao"] = ("err", "❌ " + (" | ".join(errs_ia[:2]) or "Falha ao analisar documentos."))
                st.rerun()

        if ac2.button(
            "🧠 Parecer Consolidado (IA)",
            disabled=(not pid_doc_atual) or (not tem_permissao("criar_editar_proposta")),
            use_container_width=True,
            help="Analisa documentos pendentes com IA (se houver), muda o status para APROVADO nos corretos e gera o parecer técnico consolidado.",
        ):
            st.session_state["_subaba_a1"] = "docs"
            if not api_key_gem:
                st.error("🔑 Chave da API Gemini não configurada. Adicione `GEMINI_API_KEY` nos Secrets do Streamlit ou configure na Aba 7 (Admin Master).")
            else:
                pendentes_c = [dx for dx in docs_anexados_atual if str(dx.get("status_analise") or "").upper() == "PENDENTE"]
                if pendentes_c:
                    prog_c = st.progress(0.0, text="Analisando documentos pendentes com IA antes de consolidar...")
                    for idx_c, d_meta in enumerate(pendentes_c, start=1):
                        prog_c.progress(idx_c / len(pendentes_c), text=f"Analisando com IA ({idx_c}/{len(pendentes_c)}): {d_meta['tipo_documento']}...")
                        df_c = obter_documento_completo_db(d_meta["id"])
                        if df_c:
                            ok_ic, res_ic, _ = analisar_documento_gemini(df_c, d_prop_analise, api_key_gem)
                            if ok_ic and res_ic:
                                atualizar_analise_documento_db(d_meta["id"], res_ic["status"], analise_ia_dict=res_ic)
                        if idx_c < len(pendentes_c):
                            time.sleep(1.2)
                    prog_c.empty()
                    docs_anexados_atual = listar_documentos_proposta_db(pid_doc_atual, incluir_bytes=False)
                    resultado_regras = avaliar_enquadramento_e_banco(d_prop_analise, docs_anexados_atual)

                with st.spinner("Gerando parecer técnico consolidado de enquadramento e conformidade bancária..."):
                    ok_c, res_c, err_c = gerar_parecer_consolidado_ia(d_prop_analise, resultado_regras, docs_anexados_atual, api_key_gem)
                st.session_state["_subaba_a1"] = "docs"
                if ok_c and res_c:
                    pacote_an = {
                        "regras": resultado_regras,
                        "parecer_ia": res_c,
                        "documentos": [
                            {
                                "id": x["id"],
                                "tipo_documento": x["tipo_documento"],
                                "nome_arquivo": x["nome_arquivo"],
                                "status_analise": x["status_analise"],
                                "observacao": x.get("observacao", ""),
                                "analise_ia": x.get("analise_ia") or {},
                            }
                            for x in docs_anexados_atual
                        ],
                    }
                    salvar_analise_enquadramento_proposta_db(pid_doc_atual, pacote_an)
                    registrar_auditoria("PARECER_ENQUADRAMENTO_IA", f"Proposta #{pid_doc_atual} | Veredito: {res_c.get('veredito_protocolo')}")
                    st.session_state["_msg_doc_acao"] = ("ok", "🧠 Documentos analisados pela IA e Parecer técnico consolidado gerado!")
                    st.rerun()
                else:
                    st.error(f"❌ {err_c}")

        nome_slug_doc = re.sub(r"[^A-Za-z0-9_-]+", "_", d_prop_analise.get("cliente_nome") or "PROPOSTA").strip("_") or "PROPOSTA"

        if tem_permissao("gerar_pdf"):
            if ac3.button("🖨️ Gerar Parecer (PDF)", use_container_width=True, key="btn_gerar_parecer_pdf_a1"):
                st.session_state["_subaba_a1"] = "docs"
                d_parecer_pdf = dict(d_prop_analise)
                d_parecer_pdf["analise_enquadramento"] = {
                    "regras": resultado_regras,
                    "parecer_ia": parecer_ia_salvo,
                    "documentos": docs_anexados_atual,
                }
                st.session_state["_parecer_pdf_pronto"] = (
                    f"PARECER_ENQUADRAMENTO_{nome_slug_doc}.pdf",
                    gerar_pdf_bytes(
                        d_parecer_pdf,
                        ["PARECER DE ENQUADRAMENTO E DOCUMENTOS"],
                        empresa_cfg=EMPRESA_ATUAL,
                        taxa_cheia_cfg=TAXA_CHEIA_ATUAL,
                    ),
                )
        else:
            ac3.caption("🔒 PDF restrito")

        if pid_doc_atual and docs_anexados_atual:
            if ac4.button(f"📦 Gerar Dossiê (.ZIP) [{len(docs_anexados_atual)}]", use_container_width=True, key="btn_gerar_zip_docs_a1"):
                st.session_state["_subaba_a1"] = "docs"
                with st.spinner("Empacotando documentos anexados..."):
                    st.session_state["_dossie_zip_pronto"] = (
                        f"DOSSIE_DOCS_PROP_{pid_doc_atual}_{nome_slug_doc}.zip",
                        gerar_zip_documentos_proposta(pid_doc_atual, d_prop_analise.get("cliente_nome") or "PROPOSTA"),
                    )
        else:
            ac4.button("📦 Dossiê (.ZIP)", disabled=True, use_container_width=True)

        if st.session_state.get("_parecer_pdf_pronto"):
            fn_par_dl, b_par_dl = st.session_state["_parecer_pdf_pronto"]
            cp_d1, cp_d2 = st.columns([2.2, 1.2])
            cp_d1.download_button(
                f"⬇️ Baixar PDF Pronto: {fn_par_dl}",
                data=b_par_dl,
                file_name=fn_par_dl,
                mime="application/pdf",
                use_container_width=True,
                key="dl_parecer_pdf_pronto",
            )
            if cp_d2.toggle("👁️ Visualizar Parecer PDF", value=True, key="tog_prev_parecer_a1"):
                renderizar_visualizador_pdf(b_par_dl, titulo=fn_par_dl, altura=620)
        if st.session_state.get("_dossie_zip_pronto"):
            fn_zip_dl, b_zip_dl = st.session_state["_dossie_zip_pronto"]
            st.download_button(
                f"⬇️ Baixar Dossiê ZIP Pronto: {fn_zip_dl}",
                data=b_zip_dl,
                file_name=fn_zip_dl,
                mime="application/zip",
                use_container_width=True,
                key="dl_dossie_zip_pronto",
            )

        if not api_key_gem:
            st.caption(
                "ℹ️ *Dica:* Configure `GEMINI_API_KEY` nos Secrets do Streamlit ou na Aba 7 (Admin Master) para ativar a leitura visual dos documentos pela IA Gemini."
            )

        if parecer_ia_salvo and (parecer_ia_salvo.get("parecer_enquadramento") or parecer_ia_salvo.get("parecer_bancario")):
            with st.container(border=True):
                verd = str(parecer_ia_salvo.get("veredito_protocolo") or "").replace("_", " ")
                st.markdown(f"#### 🧠 Parecer Técnico Consolidado (IA) — `{verd}`")
                st.caption(
                    f"Enquadramento sugerido: **{parecer_ia_salvo.get('enquadramento_final_sugerido', '—')}** | "
                    f"Modelo: `{parecer_ia_salvo.get('modelo_ia', 'Gemini')}` | Gerado em: {parecer_ia_salvo.get('gerado_em', '')}"
                )
                st.markdown(f"**Enquadramento no Crédito Rural (MCR):** {parecer_ia_salvo.get('parecer_enquadramento', '')}")
                st.markdown(f"**Conformidade Bancária:** {parecer_ia_salvo.get('parecer_bancario', '')}")
                if parecer_ia_salvo.get("acoes_prioritarias"):
                    st.markdown("**Ações Prioritárias antes do Protocolo:**")
                    for ac_p in parecer_ia_salvo["acoes_prioritarias"]:
                        st.markdown(f"- {ac_p}")

        with st.expander("📲 Mensagem Pronta de Pendências para Enviar no WhatsApp do Produtor", expanded=False):
            st.caption("Clique no ícone de copiar no canto superior direito da caixa abaixo para colar direto no WhatsApp Business:")
            st.code(resultado_regras["mensagem_whatsapp"], language="text")

        # --------------------------------------------------------------------
        # C. LISTA CLICÁVEL DOS DOCUMENTOS ANEXADOS (CLICA NO ARQUIVO -> ABRE O PDF/FOTO NA HORA!)
        # --------------------------------------------------------------------
        st.divider()
        st.markdown(f"#### 📁 Documentos Anexados nesta Proposta ({len(docs_anexados_atual)})")
        if not docs_anexados_atual:
            st.info("Nenhum arquivo anexado ainda nesta proposta. Use o envio rápido em lote ou por categoria acima.")
        else:
            st.caption("👆 **Clique diretamente em qualquer arquivo abaixo** para abrir a visualização automática na tela (sem baixar).")
            if qtd_pendentes_ia > 0:
                st.info(
                    f"⚪ Há **{qtd_pendentes_ia} documento(s) aguardando análise da IA**. "
                    f"Clique em **{rot_btn_ia}** acima para analisar todos e mudar automaticamente para **🟢 APROVADO**."
                )

            badge_map = {
                "APROVADO": "🟢 APROVADO",
                "ALERTA": "🟡 ALERTA",
                "REPROVADO": "🔴 REPROVADO",
                "PENDENTE": "⚪ PENDENTE",
            }
            doc_aberto_id = st.session_state.get("_doc_aberto_id")
            ids_validos_docs = {d["id"] for d in docs_anexados_atual}
            if doc_aberto_id not in ids_validos_docs:
                doc_aberto_id = None
                st.session_state["_doc_aberto_id"] = None

            for doc_item in docs_anexados_atual:
                did = doc_item["id"]
                st_d = str(doc_item.get("status_analise") or "PENDENTE").upper()
                bdg = badge_map.get(st_d, "⚪ PENDENTE")
                val_cod, val_msg = verificar_validade_documento(doc_item)
                val_badge = " | ⛔ VENCIDO" if val_cod == "VENCIDO" else (" | ⚠️ A VENCER" if val_cod == "A_VENCER" else "")
                tam_kb = max(1, int(round((doc_item.get("tamanho_bytes") or 0) / 1024.0)))
                dt_env_txt = fmt_dt_brasilia(doc_item.get("enviado_em"))
                cat_rot = ROTULOS_CATEGORIAS_DOCS.get(doc_item.get("categoria"), doc_item.get("categoria", "OUTROS"))
                mime_doc_item = str(doc_item.get("mime_type") or "").lower()
                nome_doc_low = str(doc_item.get("nome_arquivo") or "").lower()
                eh_img_doc = mime_doc_item.startswith("image/")
                eh_pdf_doc = (mime_doc_item == "application/pdf") or nome_doc_low.endswith(".pdf")
                icone_arq = "📄" if eh_pdf_doc else ("🖼️" if eh_img_doc else "📎")
                esta_aberto = (doc_aberto_id == did)
                seta_ab = "▼" if esta_aberto else "▶"

                rotulo_btn_doc = f"{seta_ab}  {icone_arq} {doc_item['tipo_documento']} — {doc_item['nome_arquivo']} ({tam_kb} KB)  •  {bdg}{val_badge}"
                st.button(
                    rotulo_btn_doc,
                    key=f"btn_abrir_doc_{did}",
                    type="primary" if esta_aberto else "secondary",
                    on_click=cb_alternar_doc_aberto,
                    args=(did,),
                    use_container_width=True,
                )

                if esta_aberto:
                    with st.container(border=True):
                        st.caption(
                            f"Categoria: **{cat_rot}** | Enviado em: **{dt_env_txt}** por `{doc_item.get('enviado_por', '')}` | "
                            f"Validade: {val_msg}"
                        )
                        df_prev_doc = obter_documento_completo_db(did)

                        # Barra de ações rápidas no topo do arquivo aberto
                        db1, db2, db3, db4 = st.columns([1.3, 1.3, 0.9, 0.9])
                        if df_prev_doc:
                            db1.download_button(
                                "⬇️ Baixar Arquivo",
                                data=df_prev_doc["conteudo_bytes"],
                                file_name=doc_item["nome_arquivo"],
                                mime=doc_item.get("mime_type") or "application/octet-stream",
                                key=f"dl_doc_pronto_{did}",
                                use_container_width=True,
                            )

                        if tem_permissao("criar_editar_proposta"):
                            if db2.button("🤖 Analisar com IA", key=f"btn_ia_doc_{did}_{st_d}", use_container_width=True):
                                st.session_state["_subaba_a1"] = "docs"
                                if not api_key_gem:
                                    st.error("🔑 Configure `GEMINI_API_KEY` nos Secrets do Streamlit ou na Aba 7 (Admin Master).")
                                elif df_prev_doc:
                                    with st.spinner(f"Analisando '{doc_item['nome_arquivo']}' com Gemini..."):
                                        ok_i, res_i, err_i = analisar_documento_gemini(df_prev_doc, d_prop_analise, api_key_gem)
                                    if ok_i and res_i:
                                        atualizar_analise_documento_db(did, res_i["status"], analise_ia_dict=res_i)
                                        st.session_state["_subaba_a1"] = "docs"
                                        st.session_state["_msg_doc_acao"] = ("ok", f"🤖 '{doc_item['nome_arquivo']}' analisado pela IA -> Status: {res_i['status']}.")
                                        st.rerun()
                                    else:
                                        st.error(f"❌ {err_i}")

                            if db3.button("🗑️ Excluir", key=f"btn_del_doc_{did}", use_container_width=True):
                                st.session_state["_subaba_a1"] = "docs"
                                st.session_state["_doc_aberto_id"] = None
                                excluir_documento_proposta_db(did)
                                st.session_state["_subaba_a1"] = "docs"
                                st.session_state["_msg_doc_acao"] = ("ok", f"🗑️ Documento '{doc_item['nome_arquivo']}' removido.")
                                st.rerun()

                        if db4.button("✖️ Fechar", key=f"btn_fechar_doc_{did}", use_container_width=True):
                            st.session_state["_subaba_a1"] = "docs"
                            st.session_state["_doc_aberto_id"] = None
                            st.rerun()

                        # VISUALIZAÇÃO AUTOMÁTICA NA TELA (sem precisar clicar em nenhum botão extra!)
                        if df_prev_doc:
                            if eh_pdf_doc:
                                renderizar_visualizador_pdf(
                                    df_prev_doc["conteudo_bytes"],
                                    titulo=f"{doc_item['tipo_documento']} — {doc_item['nome_arquivo']}",
                                    altura=620,
                                )
                            elif eh_img_doc:
                                st.image(df_prev_doc["conteudo_bytes"], caption=doc_item["nome_arquivo"], use_container_width=True)
                            else:
                                st.info("Visualização na tela disponível para arquivos PDF e imagens. Use **⬇️ Baixar Arquivo** acima para abrir este formato.")

                        ia_info = doc_item.get("analise_ia") if isinstance(doc_item.get("analise_ia"), dict) else {}
                        if ia_info and (ia_info.get("resumo") or ia_info.get("documento_identificado")):
                            st.divider()
                            st.markdown(
                                f"**🤖 Análise IA (`{ia_info.get('modelo_ia', 'Gemini')}` em {ia_info.get('analisado_em', '')}):**  \n"
                                f"- **Documento lido:** {ia_info.get('documento_identificado', '—')} "
                                f"({'✅ Confere com o tipo' if ia_info.get('corresponde_tipo_selecionado', True) else '⚠️ Tipo divergente!'})  \n"
                                f"- **Legibilidade:** `{ia_info.get('legibilidade', '—')}` | **Titular confere:** `{ia_info.get('titular_confere', '—')}`"
                            )
                            if ia_info.get("resumo"):
                                st.info(ia_info["resumo"])
                            if ia_info.get("enquadramento_credito_rural"):
                                st.markdown(f"**🌾 Impacto no Enquadramento Rural:** {ia_info['enquadramento_credito_rural']}")
                            if ia_info.get("conformidade_bancaria"):
                                st.markdown(f"**🏦 Conformidade Bancária:** {ia_info['conformidade_bancaria']}")
                            if ia_info.get("dados_extraidos"):
                                itens_ext = " | ".join(f"**{k}:** {v}" for k, v in ia_info["dados_extraidos"].items() if str(v).strip())
                                if itens_ext:
                                    st.caption(f"📌 **Dados extraídos:** {itens_ext}")
                            if ia_info.get("pendencias"):
                                st.warning("**Pendências apontadas na análise:**\n" + "\n".join(f"- {p}" for p in ia_info["pendencias"]))

                        if tem_permissao("criar_editar_proposta"):
                            with st.form(f"form_rev_doc_{did}_{st_d}"):
                                rv1, rv2, rv3, rv4 = st.columns([1.4, 1.0, 1.8, 0.8])
                                idx_tp_m = todos_tipos_ord.index(doc_item["tipo_documento"]) if doc_item["tipo_documento"] in todos_tipos_ord else 0
                                novo_tp_m = rv1.selectbox(
                                    "Tipo de documento",
                                    todos_tipos_ord,
                                    index=idx_tp_m,
                                    key=f"sel_tp_doc_{did}_{doc_item['tipo_documento']}",
                                )
                                op_st_m = ["PENDENTE", "APROVADO", "ALERTA", "REPROVADO"]
                                idx_st_m = op_st_m.index(st_d) if st_d in op_st_m else 0
                                novo_st_m = rv2.selectbox(
                                    "Status",
                                    op_st_m,
                                    index=idx_st_m,
                                    key=f"sel_st_doc_{did}_{st_d}",
                                )
                                nova_obs_m = rv3.text_input(
                                    "Observação",
                                    value=doc_item.get("observacao") or "",
                                    key=f"txt_obs_doc_{did}_{st_d}",
                                )
                                rv4.write("")
                                rv4.write("")
                                if rv4.form_submit_button("💾 Salvar", use_container_width=True):
                                    st.session_state["_subaba_a1"] = "docs"
                                    atualizar_analise_documento_db(
                                        did,
                                        novo_st_m,
                                        observacao=nova_obs_m,
                                        novo_tipo_documento=novo_tp_m,
                                    )
                                    st.session_state["_subaba_a1"] = "docs"
                                    st.session_state["_msg_doc_acao"] = ("ok", f"✅ Documento '{doc_item['nome_arquivo']}' atualizado!")
                                    st.rerun()


    executar_salvamento_automatico(origem="edicao")
    renderizar_rodape_navegacao(
        aba_proxima="🌱 2. Análise Produtiva",
        rotulo_prox="Avançar para 2. Produção",
    )

# ----------------------------------------------------------------------------
# ABA 2: ANÁLISE PRODUTIVA (COM R$ 0,00 E LINHA INTEIRA PARA NOME DA PROPRIEDADE)
# ----------------------------------------------------------------------------
elif aba_ativa == "🌱 2. Análise Produtiva":
    st.subheader("🌱 Análise Produtiva e Propriedades do Produtor")
    st.caption(
        "A primeira propriedade representa o Imóvel Beneficiado. Dentro de cada propriedade você pode informar "
        "várias variedades, idades, espaçamentos e números de pés de café. Os valores de venda e rendas extras são somados automaticamente ao final."
    )

    props = st.session_state["propriedades_lista"]
    col_add, col_rem = st.columns([1, 1])
    if col_add.button("➕ Adicionar Outra Propriedade"):
        sincronizar_widgets_para_estado()
        props.append(_propriedade_vazia())
        st.rerun()
    if len(props) > 1 and col_rem.button("➖ Remover Última Propriedade"):
        sincronizar_widgets_para_estado()
        props.pop()
        limpar_chaves_widgets()
        st.rerun()

    for idx, p in enumerate(props):
        lavs_p = _normalizar_lavouras_propriedade(p, min_linhas=2)
        titulo_box = "🏡 Propriedade 1 (Beneficiada)" if idx == 0 else f"🏡 Propriedade {idx + 1}"
        nome_exib = f" — {p.get('nome')}" if p.get("nome") else ""
        with st.expander(f"{titulo_box}{nome_exib}", expanded=(idx == 0)):
            def _pw(pref, campo_p, default_val=""):
                wk = f"_w_p_{pref}_{idx}"
                if wk not in st.session_state:
                    st.session_state[wk] = p.get(campo_p, default_val)
                return wk

            # Nome da Propriedade e Matrícula
            c_np1, c_np2 = st.columns([2.6, 1.4])
            c_np1.text_input(
                "Nome da Propriedade",
                key=_pw("nome", "nome", ""),
                on_change=cb_sync_prop_texto,
                args=(idx, "nome", "nome", "texto"),
            )
            c_np2.text_input(
                "Matrícula",
                key=_pw("mat", "matricula", ""),
                on_change=cb_sync_prop_texto,
                args=(idx, "mat", "matricula", "cru"),
            )
            p["nome"] = st.session_state.get(f"_w_p_nome_{idx}", "")
            p["matricula"] = st.session_state.get(f"_w_p_mat_{idx}", "")

            # Bloco de Múltiplas Variedades, Idade (anos), Espaçamento e Nº de Pés de Café
            st.markdown("**☕ Lavouras / Variedades de Café desta Propriedade:**")
            for l_idx, lv in enumerate(lavs_p):
                wk_var = f"_w_p_lav_var_{idx}_{l_idx}"
                wk_id = f"_w_p_lav_id_{idx}_{l_idx}"
                wk_esp = f"_w_p_lav_esp_{idx}_{l_idx}"
                wk_pes = f"_w_p_lav_pes_{idx}_{l_idx}"

                if wk_var not in st.session_state:
                    st.session_state[wk_var] = lv.get("variedades", "")
                if wk_id not in st.session_state:
                    st.session_state[wk_id] = formatar_idade_anos(lv.get("idade", ""))
                if wk_esp not in st.session_state:
                    st.session_state[wk_esp] = lv.get("espacamento", "")
                if wk_pes not in st.session_state:
                    st.session_state[wk_pes] = num_int_ou_none(lv.get("num_pes"))

                lc1, lc2, lc3, lc4 = st.columns([1.6, 1.0, 1.1, 1.1])
                lc1.text_input(
                    f"Variedades ({l_idx + 1}º lote)",
                    key=wk_var,
                    on_change=cb_sync_lavoura_texto,
                    args=(idx, l_idx, "var", "variedades", "texto"),
                    placeholder="Ex.: Catuaí Vermelho",
                )
                lc2.text_input(
                    f"Idade ({l_idx + 1}º lote — anos)",
                    key=wk_id,
                    on_change=cb_sync_lavoura_texto,
                    args=(idx, l_idx, "id", "idade", "idade"),
                    placeholder="Ex.: 8 (vira 8 anos)",
                )
                lc3.text_input(
                    f"Espaçamento ({l_idx + 1}º lote)",
                    key=wk_esp,
                    on_change=cb_sync_lavoura_texto,
                    args=(idx, l_idx, "esp", "espacamento", "cru"),
                    placeholder="Ex.: 3,0 x 0,7 m",
                )
                lc4.number_input(
                    f"Nº Pés de Café ({l_idx + 1}º lote)",
                    min_value=0,
                    step=100,
                    key=wk_pes,
                    on_change=cb_sync_lavoura_texto,
                    args=(idx, l_idx, "pes", "num_pes", "int"),
                    placeholder="",
                )
                lv["variedades"] = st.session_state.get(wk_var, "")
                lv["idade"] = st.session_state.get(wk_id, "")
                lv["espacamento"] = st.session_state.get(wk_esp, "")
                lv["num_pes"] = num_int_ou_none(st.session_state.get(wk_pes))

            _consolidar_lavouras_propriedade(p)
            tot_pes_p = p.get("num_pes_total") or 0

            b_lv1, b_lv2, b_lv3 = st.columns([1.4, 1.4, 1.6])
            if b_lv1.button("➕ Adicionar Mais Variedade / Talhão", key=f"btn_add_lav_{idx}", use_container_width=True):
                sincronizar_widgets_para_estado()
                lavs_p.append(_lavoura_cafe_vazia())
                st.rerun()
            if len(lavs_p) > 1:
                if b_lv2.button("➖ Remover Última Variedade", key=f"btn_rem_lav_{idx}", use_container_width=True):
                    sincronizar_widgets_para_estado()
                    lavs_p.pop()
                    _consolidar_lavouras_propriedade(p)
                    limpar_chaves_widgets()
                    st.rerun()
            if tot_pes_p > 0:
                tot_pes_fmt = f"{int(tot_pes_p):,}".replace(",", ".")
                b_lv3.info(f"🌱 **Total nesta propriedade:** {tot_pes_fmt} pés")

            st.markdown("<hr style='margin: 8px 0; border: none; border-top: 1px solid #E2E8F0;'>", unsafe_allow_html=True)

            # Produção e Previsão por Safra (acrescenta automaticamente 'sacas')
            r3c1, r3c2, r3c3, r3c4 = st.columns(4)
            for _pref_pr, _campo_pr in [("pr27", "prev_2027"), ("p26", "prod_2026"), ("p25", "prod_2025"), ("p24", "prod_2024")]:
                _wk_pr = f"_w_p_{_pref_pr}_{idx}"
                if _wk_pr not in st.session_state:
                    st.session_state[_wk_pr] = formatar_colheita_sacas(p.get(_campo_pr, ""))
            r3c1.text_input(
                "Previsão Safra 2027 (sacas)",
                key=f"_w_p_pr27_{idx}",
                on_change=cb_sync_prop_texto,
                args=(idx, "pr27", "prev_2027", "sacas"),
                placeholder="Ex.: 320 (vira 320 sacas)",
            )
            r3c2.text_input(
                "Produção 2026 (sacas)",
                key=f"_w_p_p26_{idx}",
                on_change=cb_sync_prop_texto,
                args=(idx, "p26", "prod_2026", "sacas"),
                placeholder="Ex.: 280 (vira 280 sacas)",
            )
            r3c3.text_input(
                "Produção 2025 (sacas)",
                key=f"_w_p_p25_{idx}",
                on_change=cb_sync_prop_texto,
                args=(idx, "p25", "prod_2025", "sacas"),
                placeholder="Ex.: 250 (vira 250 sacas)",
            )
            r3c4.text_input(
                "Produção 2024 (sacas)",
                key=f"_w_p_p24_{idx}",
                on_change=cb_sync_prop_texto,
                args=(idx, "p24", "prod_2024", "sacas"),
                placeholder="Ex.: 240 (vira 240 sacas)",
            )
            p["prev_2027"] = st.session_state.get(f"_w_p_pr27_{idx}", "")
            p["prod_2026"] = st.session_state.get(f"_w_p_p26_{idx}", "")
            p["prod_2025"] = st.session_state.get(f"_w_p_p25_{idx}", "")
            p["prod_2024"] = st.session_state.get(f"_w_p_p24_{idx}", "")

            # Valores de Venda por Safra
            r4c1, r4c2, r4c3 = st.columns(3)
            for pref_v, campo_v in [("v26", "venda_2026"), ("v25", "venda_2025"), ("v24", "venda_2024")]:
                wk_v = f"_w_p_{pref_v}_{idx}"
                if wk_v not in st.session_state:
                    st.session_state[wk_v] = fmt_input_moeda_br(p.get(campo_v))
            r4c1.text_input(
                "Valor de Venda 2026 (R$)",
                key=f"_w_p_v26_{idx}",
                on_change=cb_sync_prop_moeda,
                args=(idx, "v26", "venda_2026"),
                placeholder="Ex.: R$ 10.000,00",
            )
            r4c2.text_input(
                "Valor de Venda 2025 (R$)",
                key=f"_w_p_v25_{idx}",
                on_change=cb_sync_prop_moeda,
                args=(idx, "v25", "venda_2025"),
                placeholder="Ex.: R$ 10.000,00",
            )
            r4c3.text_input(
                "Valor de Venda 2024 (R$)",
                key=f"_w_p_v24_{idx}",
                on_change=cb_sync_prop_moeda,
                args=(idx, "v24", "venda_2024"),
                placeholder="Ex.: R$ 10.000,00",
            )
            p["venda_2026"] = parse_moeda_br(st.session_state.get(f"_w_p_v26_{idx}"))
            p["venda_2025"] = parse_moeda_br(st.session_state.get(f"_w_p_v25_{idx}"))
            p["venda_2024"] = parse_moeda_br(st.session_state.get(f"_w_p_v24_{idx}"))

    st.divider()
    sem = st.session_state["semoventes"]
    for campo_si in ("vacas_leite", "boi_corte", "novilhas", "bezerros"):
        if f"_w_sem_{campo_si}" not in st.session_state:
            st.session_state[f"_w_sem_{campo_si}"] = num_int_ou_none(sem.get(campo_si))
    if "_w_sem_litros_dia" not in st.session_state:
        st.session_state["_w_sem_litros_dia"] = num_float_ou_none(sem.get("litros_dia"))
    if "_w_sem_preco_litro" not in st.session_state:
        st.session_state["_w_sem_preco_litro"] = fmt_input_moeda_br(sem.get("preco_litro"))

    tem_semoventes = any(
        bool(sem.get(k))
        for k in ("vacas_leite", "litros_dia", "preco_litro", "boi_corte", "novilhas", "bezerros")
    )
    with st.expander("🐄 Semoventes (Vacas de Leite, Boi de Corte, Novilhas e Bezerros)", expanded=tem_semoventes):
        s1, s2, s3 = st.columns(3)
        sem["vacas_leite"] = s1.number_input("Vacas de Leite (qtd)", min_value=0, step=1, key="_w_sem_vacas_leite", placeholder="")
        sem["litros_dia"] = s2.number_input("Litros por Dia", min_value=0.0, step=5.0, key="_w_sem_litros_dia", placeholder="")
        s3.text_input(
            "Preço por Litro (R$)",
            key="_w_sem_preco_litro",
            on_change=cb_sync_sem_moeda,
            args=("preco_litro",),
            placeholder="Ex.: R$ 2,45",
        )
        sem["preco_litro"] = parse_moeda_br(st.session_state.get("_w_sem_preco_litro"))

        s4, s5, s6 = st.columns(3)
        sem["boi_corte"] = s4.number_input("Boi de Corte (qtd)", min_value=0, step=1, key="_w_sem_boi_corte", placeholder="")
        sem["novilhas"] = s5.number_input("Novilhas (qtd)", min_value=0, step=1, key="_w_sem_novilhas", placeholder="")
        sem["bezerros"] = s6.number_input("Bezerros (qtd)", min_value=0, step=1, key="_w_sem_bezerros", placeholder="")

    st.markdown("#### 💼 Renda Extra e Relação de Bens")
    re1, re2, re3, re4 = st.columns([2, 1, 2, 1])
    re1.text_input("Renda Extra 1 (Descrição)", key=preparar_widget("renda_extra_1_desc"), on_change=cb_sync_campo, args=("renda_extra_1_desc",))
    re2.text_input(
        "Valor Renda 1 (R$)",
        key=preparar_widget_moeda("renda_extra_1_val"),
        on_change=cb_sync_campo,
        args=("renda_extra_1_val", False, True),
        placeholder="Ex.: R$ 10.000,00",
    )
    re3.text_input("Renda Extra 2 (Descrição)", key=preparar_widget("renda_extra_2_desc"), on_change=cb_sync_campo, args=("renda_extra_2_desc",))
    re4.text_input(
        "Valor Renda 2 (R$)",
        key=preparar_widget_moeda("renda_extra_2_val"),
        on_change=cb_sync_campo,
        args=("renda_extra_2_val", False, True),
        placeholder="Ex.: R$ 10.000,00",
    )

    st.text_area("Relação de Bens (máquinas, veículos, benfeitorias)", key=preparar_widget("bens"), on_change=cb_sync_campo, args=("bens",), height=80)

    # OBSERVAÇÃO PARA CONTROLE INTERNO DA PRODUÇÃO (NÃO SAI NA IMPRESSÃO!)
    st.divider()
    st.markdown("#### 📝 Observações da Produção — Controle Interno (NÃO sai na impressão)")
    st.text_area(
        "Anotações internas sobre lavouras, talhões, produtividade, pendências de guias/notas ou conferência técnica (uso exclusivo da equipe — nunca sai em nenhum PDF):",
        key=preparar_widget("observacoes_internas_producao"),
        on_change=cb_sync_campo,
        args=("observacoes_internas_producao",),
        height=85,
        placeholder="Ex.: Talhão 1 recepado em 2025; aguardar notas fiscais da cooperativa para fechar renda 2026...",
    )

    resumo_prod = montar_dicionario_proposta()
    total_geral_pes_cafe = sum(int(px.get("num_pes_total") or px.get("num_pes") or 0) for px in props)
    with st.container(border=True):
        st.markdown("#### 💵 Resumo Produtivo e Renda Bruta Anual (Renda sai somada na impressão quando preenchida)")
        rp0, rp1, rp2, rp3 = st.columns(4)
        tot_pes_geral_fmt = f"{total_geral_pes_cafe:,}".replace(",", ".") if total_geral_pes_cafe > 0 else "&nbsp;"
        rp0.markdown(f"**Total Geral de Pés de Café:**\n\n### {tot_pes_geral_fmt}")
        rp1.markdown(f"**Soma Vendas 2026 (Propriedades):**\n\n### {fmt_moeda(resumo_prod['soma_vendas_2026']) or '&nbsp;'}")
        rp2.markdown(f"**Soma Rendas Extras:**\n\n### {fmt_moeda(resumo_prod['soma_rendas_extras']) or '&nbsp;'}")
        rp3.markdown(f"**RENDA BRUTA ANUAL TOTAL:**\n\n### {fmt_moeda(resumo_prod['renda_bruta_anual']) or '&nbsp;'}")

    executar_salvamento_automatico(origem="edicao")
    renderizar_rodape_navegacao(
        aba_anterior="📋 1. Nova Proposta & Cliente",
        rotulo_ant="Voltar: 1. Proposta",
        aba_proxima="🧾 3. Ordem de Serviço & LGPD",
        rotulo_prox="Avançar para 3. OS & LGPD",
    )

# ----------------------------------------------------------------------------
# ABA 3: ORDEM DE SERVIÇO & LGPD
# ----------------------------------------------------------------------------
elif aba_ativa == "🧾 3. Ordem de Serviço & LGPD":
    st.subheader("🧾 Ordem de Serviço")
    liberado_desconto = pode_dar_desconto_os()

    if liberado_desconto:
        st.caption(
            "Configure abaixo a faixa de honorários, eventuais descontos ou acréscimos e a forma de pagamento. "
            "Na impressão, o cliente verá apenas o Subtotal, a porcentagem de Desconto concedida e o Total a Pagar."
        )
    else:
        st.caption(
            "Configure abaixo eventuais acréscimos e a forma de pagamento da Ordem de Serviço. "
            "Os honorários seguem a tabela padrão do escritório."
        )

    st.text_area(
        "Descrição do Serviço (preenchida automaticamente pela Linha + Serviço escolhidos na Aba 1):",
        key=preparar_widget("descricao_servico"),
        on_change=cb_sync_campo,
        args=("descricao_servico",),
        height=95,
    )

    if liberado_desconto:
        # Visível EXCLUSIVAMENTE para Admins (Master / Operacional) e Supervisores
        os1, os2, os3 = st.columns([2.2, 1.1, 1.1])
        opcoes_faixa_chaves = sorted(
            list(FAIXAS_HONORARIOS_ATUAL.keys()),
            key=lambda k: chave_alfabetica_ptbr(FAIXAS_HONORARIOS_ATUAL[k]["rotulo"]),
        )
        os1.selectbox(
            "Faixa de Honorários (Define a porcentagem de desconto)",
            options=opcoes_faixa_chaves,
            format_func=lambda k: FAIXAS_HONORARIOS_ATUAL[k]["rotulo"],
            key=preparar_widget_lista("faixa_honorario_idx", opcoes_faixa_chaves),
            on_change=cb_sync_campo,
            args=("faixa_honorario_idx",),
        )
        os2.text_input(
            "Desconto Extra Manual (R$)",
            key=preparar_widget_moeda("desconto_extra"),
            on_change=cb_sync_campo,
            args=("desconto_extra", False, True),
            placeholder="Ex.: R$ 500,00",
        )
        os3.text_input(
            "Acréscimos (R$)",
            key=preparar_widget_moeda("acrescimos"),
            on_change=cb_sync_campo,
            args=("acrescimos", False, True),
            placeholder="Ex.: R$ 500,00",
        )
    else:
        # Atendentes e outros perfis NÃO visualizam nem acessam campos de desconto
        if not st.session_state.get("proposta_id_edicao"):
            definir_campo("faixa_honorario_idx", 2, atualizar_widget=False)
            definir_campo("desconto_extra", None, atualizar_widget=False)

        os_ac, os_fp = st.columns([1.2, 2.8])
        os_ac.text_input(
            "Acréscimos (R$)",
            key=preparar_widget_moeda("acrescimos"),
            on_change=cb_sync_campo,
            args=("acrescimos", False, True),
            placeholder="Ex.: R$ 500,00",
        )
        os_fp.text_input(
            "Forma de Pagamento",
            key=preparar_widget("forma_pagamento"),
            on_change=cb_sync_campo,
            args=("forma_pagamento",),
        )

    if liberado_desconto:
        st.text_input(
            "Forma de Pagamento",
            key=preparar_widget("forma_pagamento"),
            on_change=cb_sync_campo,
            args=("forma_pagamento",),
        )

    st.text_area(
        "Detalhamento / Origem dos Acréscimos e Taxas Adicionais (opcional — sai especificado na Ordem de Serviço):",
        key=preparar_widget("descricao_acrescimos"),
        on_change=cb_sync_campo,
        args=("descricao_acrescimos",),
        height=70,
        placeholder="Ex.: Emissão de Certidão de Inteiro Teor (R$ 150,00) + Atualização de CAR/CCIR (R$ 200,00)...",
    )

    # Painel financeiro espaçoso e bem organizado
    d_calc = montar_dicionario_proposta()
    val_prop_c = float(d_calc["valor_proposto"] or 0.0)
    desc_tot_c = float(d_calc["desconto"] or 0.0)
    if val_prop_c > 0 and desc_tot_c > 0:
        pct_desc_vis = (desc_tot_c / val_prop_c) * 100.0 if d_calc["desconto_extra"] else (d_calc["percentual_desconto_faixa"] * 100.0)
        txt_pct_desc_vis = fmt_pct_br(pct_desc_vis)
    else:
        txt_pct_desc_vis = "Sem desconto"

    if d_calc["valor_proposto"] and d_calc["percentual_honorario"] == 0 and not d_calc["valor_total_os"]:
        tot_txt = "ISENTO"
    else:
        tot_txt = fmt_moeda(d_calc["valor_total_os"]) or "—"

    with st.container(border=True):
        st.markdown("#### 💰 Resumo Financeiro da Ordem de Serviço")
        r1a, r1b = st.columns(2)
        r1a.markdown(f"**Valor Proposto da Operação:**\n\n### {fmt_moeda(d_calc['valor_proposto']) or '—'}")
        r1b.markdown(f"**Subtotal (Honorários {fmt_pct_br(TAXA_CHEIA_ATUAL * 100)}):**\n\n### {fmt_moeda(d_calc['valor_cheio_os']) or '—'}")

        st.divider()
        if liberado_desconto:
            r2a, r2b, r2c = st.columns(3)
            r2a.markdown(f"**Porcentagem de Desconto (sai na OS):**\n\n#### {txt_pct_desc_vis}")
            r2b.markdown(f"**Desconto em Reais (controle interno):**\n\n#### {('- ' + fmt_moeda(d_calc['desconto'])) if d_calc['desconto'] else '—'}")
            r2c.markdown(f"**Acréscimos:**\n\n#### {fmt_moeda(d_calc['acrescimos']) or '—'}")
        else:
            st.markdown(f"**Acréscimos:**\n\n#### {fmt_moeda(d_calc['acrescimos']) or '—'}")

        st.divider()
        st.success(f"### ✅ TOTAL A PAGAR NA ORDEM DE SERVIÇO:  {tot_txt}")

    st.divider()
    st.subheader("🔒 Conferência do Termo LGPD (Proteção de Dados)")
    cnpj_cont_txt = fmt_doc(d_calc["contabilidade_cnpj"])
    cont_linha = f"{d_calc['contabilidade_nome']} (CNPJ: {cnpj_cont_txt})" if (d_calc["contabilidade_nome"] and cnpj_cont_txt) else d_calc["contabilidade_nome"]

    st.info(
        f"**Titular:** {d_calc['cliente_nome']}  |  **CPF/CNPJ:** {fmt_doc(d_calc['cliente_cpf'])}\n\n"
        f"**Contabilidade:** {cont_linha}\n\n"
        "Este documento é válido para todas as instituições financeiras e cooperativas de crédito."
    )
    st.text_input(
        "🔑 Senha Gov.br do Produtor (opcional — sai no espaço dedicado do Termo de Consentimento / Imagem; deixe vazio para preencher à mão):",
        key=preparar_widget("senha_gov_br"),
        on_change=cb_sync_campo,
        args=("senha_gov_br",),
        placeholder="Deixe em branco para o cliente anotar à mão no termo impresso",
    )

    if tem_permissao("criar_editar_proposta"):
        if st.button("💾 Salvar Proposta e Atualizar Cadastro no Banco", type="primary", use_container_width=True):
            pid = salvar_tudo_no_banco(silencioso=False)
            if pid:
                st.success(f"✅ Proposta #{pid} salva com sucesso no PostgreSQL! Agora você pode gerar os PDFs na Aba 4.")
    else:
        st.warning("🔒 Seu perfil é Somente Consulta. Peça ao Administrador para liberar permissão de criação/edição.")

    executar_salvamento_automatico(origem="edicao")
    renderizar_rodape_navegacao(
        aba_anterior="🌱 2. Análise Produtiva",
        rotulo_ant="Voltar: 2. Produção",
        aba_proxima="🖨️ 4. Imprimir / PDFs (P&B)",
        rotulo_prox="Avançar para 4. PDFs",
    )


# ----------------------------------------------------------------------------
# ABA 4: IMPRESSÃO / PDFs (P&B, MARGENS CONFORTÁVEIS, 1 FOLHA A4, MARCA D'ÁGUA)
# ----------------------------------------------------------------------------
elif aba_ativa == "🖨️ 4. Imprimir / PDFs (P&B)":
    st.subheader("🖨️ Impressão de Pacotes Bancários e Documentos Avulsos")
    if not tem_permissao("gerar_pdf"):
        st.warning("🔒 Seu usuário não tem autorização para gerar/imprimir PDFs. Solicite liberação ao Administrador.")
    else:
        st.info(
            "🖨️ **Padrão de Impressão Ativado:** Preto e Branco • Margens confortáveis (1,4 cm × 1,3 cm) • "
            "Distribuição equilibrada em 1 folha A4 por documento • Marca d'água oficial da Regularize em todas as folhas."
        )

        d_pdf = montar_dicionario_proposta()
        nome_arquivo_base = re.sub(r"[^A-Za-z0-9_-]+", "_", d_pdf["cliente_nome"] or "PROPOSTA").strip("_")

        dt_hoje_a4 = hoje_brasilia()
        dt_hoje_a4_br = dt_hoje_a4.strftime("%d/%m/%Y")
        dt_inc_a4 = d_pdf.get("data_proposta")
        dt_inc_a4_br = dt_inc_a4.strftime("%d/%m/%Y") if isinstance(dt_inc_a4, (date, datetime)) else (str(dt_inc_a4 or "") or dt_hoje_a4_br)
        usar_data_hoje_a4 = st.toggle(
            f"📅 Usar data do dia atual ({dt_hoje_a4_br}) na impressão e envio — mantém preservada a data inicial da inclusão ({dt_inc_a4_br})",
            value=True,
            key="tog_usar_data_atual_pdf_a4",
            help="Ativado por padrão: todos os PDFs (proposta, ordem de serviço, LGPD, checklist e formulários bancários) saem com a data de hoje e a data inicial de inclusão continua salva intacta no banco.",
        )
        if usar_data_hoje_a4 and dt_inc_a4_br != dt_hoje_a4_br:
            st.caption(
                f"📌 **Data Inicial (Inclusão no histórico):** `{dt_inc_a4_br}` (preservada)  •  "
                f"**Data nos PDFs (Impressão / Envio):** `{dt_hoje_a4_br}` (dia atual)"
            )

        if "_aba4_preview_alvo" not in st.session_state:
            st.session_state["_aba4_preview_alvo"] = "pacote"

        col_pac, col_ind = st.columns(2)

        with col_pac:
            st.markdown("### 📦 Pacote Completo por Instituição")
            opcoes_pacotes_ord = ordenar_alfabetico_ptbr(list(PACOTES_BANCOS.keys()))
            # Pré-seleciona o pacote compatível com a instituição escolhida (ex.: SICOOB (Agrocredi) -> SICOOB)
            banco_prop_up = str(d_pdf.get("banco_destino") or "").upper()
            idx_pac_default = 0
            for i_pk, pk in enumerate(opcoes_pacotes_ord):
                if pk != "PACOTE CLIENTE (SEM BANCO)" and (banco_prop_up == pk or banco_prop_up.startswith(pk)):
                    idx_pac_default = i_pk
                    break
            banco_pacote = st.selectbox(
                "Escolha o Pacote Bancário (visualização automática):",
                opcoes_pacotes_ord,
                index=idx_pac_default,
                key="sel_pacote_a4",
                on_change=cb_a4_selecionar_preview,
                args=("pacote",),
            )
            opcoes_docs_cli_ord = ordenar_alfabetico_ptbr(DOCUMENTOS_CLIENTE_PADRAO + ["GALPÃO DE GRÃOS", "CHECKLIST DE DOCUMENTOS"])
            incluir_abas_cliente = st.multiselect(
                "Quais documentos do cliente incluir no início do pacote?",
                options=opcoes_docs_cli_ord,
                default=DOCUMENTOS_CLIENTE_PADRAO,
                key="msel_docs_cli_a4",
                on_change=cb_a4_selecionar_preview,
                args=("pacote",),
            )
            incluir_aval = st.checkbox(
                "Incluir folhas de Avalista e Cônjuge (quando preenchidos no Banco do Brasil)",
                value=True,
                key="chk_aval_a4",
                on_change=cb_a4_selecionar_preview,
                args=("pacote",),
            )
            tem_glebas_pdf = bool(d_pdf.get("glebas_kml"))
            incluir_geo_no_pacote = False
            if tem_glebas_pdf:
                incluir_geo_no_pacote = st.checkbox(
                    "Incluir anexo 'Croqui & Memorial Georreferenciado' junto neste pacote",
                    value=False,
                    key="chk_geo_pac_a4",
                    on_change=cb_a4_selecionar_preview,
                    args=("pacote",),
                    help="Desmarcado por padrão — o croqui georreferenciado só é impresso quando você solicitar.",
                )

            docs_do_pacote = list(incluir_abas_cliente) + list(PACOTES_BANCOS[banco_pacote])
            if banco_pacote == "BANCO DO BRASIL" and incluir_aval:
                if d_pdf["avalista_nome"]:
                    docs_do_pacote.extend(["BB AVAL", "SICOR AVAL"])
                if d_pdf["conjuge_avalista_nome"]:
                    docs_do_pacote.extend(["BB CONJUGE AVAL", "SICOR CONJUGE AVAL"])
            if incluir_geo_no_pacote:
                docs_do_pacote.append("CROQUI GEORREFERENCIADO")

            st.caption(f"Total de folhas A4 neste PDF: **{len(docs_do_pacote)}** (" + ", ".join(docs_do_pacote) + ")")
            pdf_pacote = None
            pdfs_multibanco_map = {}
            if docs_do_pacote:
                pdf_pacote = gerar_pdf_bytes(
                    d_pdf,
                    docs_do_pacote,
                    empresa_cfg=EMPRESA_ATUAL,
                    taxa_cheia_cfg=TAXA_CHEIA_ATUAL,
                    usar_data_atual=usar_data_hoje_a4,
                )
                eh_pac_vis = st.session_state.get("_aba4_preview_alvo") == "pacote"
                bp_vis, bp_dl = st.columns([1.8, 1.0])
                bp_vis.button(
                    f"📄 {'👁️ ' if eh_pac_vis else ''}Pacote {banco_pacote} ({len(docs_do_pacote)} fls)",
                    key="btn_arq_a4_pacote",
                    type="primary" if eh_pac_vis else "secondary",
                    on_click=cb_a4_selecionar_preview,
                    args=("pacote",),
                    use_container_width=True,
                )
                bp_dl.download_button(
                    label="📥 Baixar",
                    data=pdf_pacote,
                    file_name=f"PACOTE_{banco_pacote.replace(' ', '_')}_{nome_arquivo_base}.pdf",
                    mime="application/pdf",
                    on_click=cb_registrar_impressao_envio_db,
                    args=(d_pdf.get("proposta_id"), usar_data_hoje_a4),
                    use_container_width=True,
                )

            # Painel Multibanco: aparece automaticamente quando a proposta tem 2 ou mais bancos!
            todos_bancos_a4 = obter_todos_bancos_proposta(d_pdf)
            if len(todos_bancos_a4) > 1:
                st.divider()
                with st.container(border=True):
                    st.markdown(f"#### 🏦 Pacotes Individuais Multibanco ({len(todos_bancos_a4)} Bancos)")
                    st.caption(
                        "Clique no pacote de qualquer banco abaixo para visualizar na hora — ou use **📥** para baixar."
                    )
                    for idx_mb4, b4 in enumerate(todos_bancos_a4, start=1):
                        nm_b4 = b4["banco"]
                        mn_b4 = b4.get("municipio") or d_pdf.get("banco_municipio", "")
                        pac_b4 = resolver_pacote_para_banco(nm_b4)
                        d_b4 = dict(d_pdf)
                        d_b4["banco_destino"] = nm_b4
                        d_b4["banco_municipio"] = mn_b4
                        docs_b4 = montar_docs_do_pacote_banco(
                            d_b4,
                            pac_b4,
                            incluir_abas_cliente,
                            incluir_aval=incluir_aval,
                            incluir_geo_no_pacote=incluir_geo_no_pacote,
                        )
                        if docs_b4:
                            pdf_b4 = gerar_pdf_bytes(
                                d_b4,
                                docs_b4,
                                empresa_cfg=EMPRESA_ATUAL,
                                taxa_cheia_cfg=TAXA_CHEIA_ATUAL,
                                usar_data_atual=usar_data_hoje_a4,
                            )
                            slug_b4 = re.sub(r"[^A-Za-z0-9_-]+", "_", nm_b4).strip("_")[:35]
                            rot_tag = "⭐ Principal" if b4.get("principal") else b4.get("status", "Adicional")
                            chave_mb_prev = f"mb_{idx_mb4}_{slug_b4}"
                            pdfs_multibanco_map[chave_mb_prev] = (f"{idx_mb4}º Pacote — {nm_b4} ({len(docs_b4)} folhas)", pdf_b4)
                            eh_mb_vis = st.session_state.get("_aba4_preview_alvo") == chave_mb_prev
                            mb_c1, mb_c2 = st.columns([2.3, 0.8])
                            mb_c1.button(
                                label=f"📄 {idx_mb4}º Pacote — {nm_b4} ({rot_tag} • {len(docs_b4)} fls)",
                                key=f"btn_arq_a4_{chave_mb_prev}",
                                type="primary" if eh_mb_vis else "secondary",
                                on_click=cb_a4_selecionar_preview,
                                args=(chave_mb_prev,),
                                use_container_width=True,
                            )
                            mb_c2.download_button(
                                label="📥",
                                data=pdf_b4,
                                file_name=f"{idx_mb4:02d}_PACOTE_{slug_b4}_{nome_arquivo_base}.pdf",
                                mime="application/pdf",
                                key=f"dl_pdf_multibanco_{idx_mb4}_{slug_b4}",
                                on_click=cb_registrar_impressao_envio_db,
                                args=(d_pdf.get("proposta_id"), usar_data_hoje_a4),
                                help=f"Baixar Pacote {nm_b4}",
                                use_container_width=True,
                            )

                    zip_mb_bytes = gerar_zip_pacotes_multibanco(
                        d_pdf,
                        todos_bancos_a4,
                        incluir_abas_cliente,
                        incluir_aval=incluir_aval,
                        incluir_geo_no_pacote=incluir_geo_no_pacote,
                        usar_data_atual=usar_data_hoje_a4,
                    )
                    st.download_button(
                        label=f"📦 Baixar TODOS os {len(todos_bancos_a4)} Pacotes Bancários Juntos (.ZIP)",
                        data=zip_mb_bytes,
                        file_name=f"PACOTES_MULTIBANCO_{nome_arquivo_base}.zip",
                        mime="application/zip",
                        type="primary",
                        key="dl_zip_todos_pacotes_multibanco",
                        on_click=cb_registrar_impressao_envio_db,
                        args=(d_pdf.get("proposta_id"), usar_data_hoje_a4),
                        use_container_width=True,
                    )

        with col_ind:
            st.markdown("### 📄 Documento Individual (1 Folha A4)")
            doc_avulso = st.selectbox(
                f"Escolha qualquer um dos {len(TODOS_OS_DOCUMENTOS)} documentos (abre automaticamente):",
                ordenar_alfabetico_ptbr(TODOS_OS_DOCUMENTOS),
                key="sel_doc_avulso_a4",
                on_change=cb_a4_selecionar_preview,
                args=("individual",),
            )
            pdf_avulso = gerar_pdf_bytes(
                d_pdf,
                [doc_avulso],
                empresa_cfg=EMPRESA_ATUAL,
                taxa_cheia_cfg=TAXA_CHEIA_ATUAL,
                usar_data_atual=usar_data_hoje_a4,
            )
            eh_ind_vis = st.session_state.get("_aba4_preview_alvo") == "individual"
            bi_vis, bi_dl = st.columns([1.8, 1.0])
            bi_vis.button(
                f"📄 {'👁️ ' if eh_ind_vis else ''}{doc_avulso} (1 folha)",
                key="btn_arq_a4_individual",
                type="primary" if eh_ind_vis else "secondary",
                on_click=cb_a4_selecionar_preview,
                args=("individual",),
                use_container_width=True,
            )
            bi_dl.download_button(
                label="📥 Baixar",
                data=pdf_avulso,
                file_name=f"{doc_avulso.replace(' ', '_')}_{nome_arquivo_base}.pdf",
                mime="application/pdf",
                on_click=cb_registrar_impressao_envio_db,
                args=(d_pdf.get("proposta_id"), usar_data_hoje_a4),
                use_container_width=True,
            )

        # Visualizador Automático em Largura Total (abre automaticamente ao escolher ou clicar no arquivo!)
        alvo_prev_a4 = st.session_state.get("_aba4_preview_alvo")
        if alvo_prev_a4:
            bytes_prev_a4 = None
            tit_prev_a4 = ""
            if alvo_prev_a4 == "pacote" and pdf_pacote:
                bytes_prev_a4 = pdf_pacote
                tit_prev_a4 = f"Pacote {banco_pacote} ({len(docs_do_pacote)} folhas) — {d_pdf.get('cliente_nome') or 'Proposta'}"
            elif alvo_prev_a4 == "individual" and pdf_avulso:
                bytes_prev_a4 = pdf_avulso
                tit_prev_a4 = f"{doc_avulso} — {d_pdf.get('cliente_nome') or 'Proposta'}"
            elif alvo_prev_a4 in pdfs_multibanco_map:
                tit_prev_a4, bytes_prev_a4 = pdfs_multibanco_map[alvo_prev_a4]

            if bytes_prev_a4:
                st.divider()
                pv_t1, pv_t2 = st.columns([3.2, 0.9])
                pv_t1.markdown(f"#### 👁️ Visualização Automática na Tela: **{tit_prev_a4}**")
                if pv_t2.button("✖️ Ocultar", key="btn_fechar_vis_a4", use_container_width=True):
                    st.session_state["_aba4_preview_alvo"] = None
                    st.rerun()
                renderizar_visualizador_pdf(bytes_prev_a4, titulo=tit_prev_a4, altura=680)

        # Parecer de Enquadramento (MCR 2026/2027) e Conformidade Bancária — impressão sob demanda!
        docs_a4 = listar_documentos_proposta_db(d_pdf.get("proposta_id"), incluir_bytes=False) if d_pdf.get("proposta_id") else []
        if docs_a4 or d_pdf.get("analise_enquadramento"):
            st.divider()
            regras_a4 = avaliar_enquadramento_e_banco(d_pdf, docs_a4)
            ae_salvo_a4 = d_pdf.get("analise_enquadramento") if isinstance(d_pdf.get("analise_enquadramento"), dict) else {}
            d_par_a4 = dict(d_pdf)
            d_par_a4["analise_enquadramento"] = {
                "regras": regras_a4,
                "parecer_ia": ae_salvo_a4.get("parecer_ia") if isinstance(ae_salvo_a4.get("parecer_ia"), dict) else {},
                "documentos": docs_a4,
            }
            st.info(
                f"🌾 **Parecer de Enquadramento & Documentos:** {regras_a4['status_geral']} | "
                f"Faixa MCR: **{regras_a4['faixa_mcr_recomendada']}** | Prontidão: **{regras_a4['score_prontidao']}%** "
                f"({len(docs_a4)} documento(s) anexado(s))."
            )
            c_p4_pdf, c_p4_vis, c_p4_zip = st.columns([1.8, 1.0, 1.4])
            pdf_par_a4 = gerar_pdf_bytes(d_par_a4, ["PARECER DE ENQUADRAMENTO E DOCUMENTOS"], empresa_cfg=EMPRESA_ATUAL, taxa_cheia_cfg=TAXA_CHEIA_ATUAL, usar_data_atual=usar_data_hoje_a4)
            c_p4_pdf.download_button(
                label="🖨️ Baixar Parecer de Enquadramento (PDF)",
                data=pdf_par_a4,
                file_name=f"PARECER_ENQUADRAMENTO_{nome_arquivo_base}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
            ver_par_a4 = c_p4_vis.toggle("👁️ Visualizar PDF", key="tog_prev_parecer_a4")
            if docs_a4 and d_pdf.get("proposta_id"):
                if st.session_state.get("_aba4_zip_pronto_pid") == d_pdf["proposta_id"] and st.session_state.get("_aba4_zip_pronto_bytes"):
                    c_p4_zip.download_button(
                        label=f"⬇️ Baixar Dossiê ZIP Pronto [{len(docs_a4)}]",
                        data=st.session_state["_aba4_zip_pronto_bytes"],
                        file_name=f"DOSSIE_DOCS_PROP_{d_pdf['proposta_id']}_{nome_arquivo_base}.zip",
                        mime="application/zip",
                        use_container_width=True,
                    )
                else:
                    if c_p4_zip.button(f"📦 Preparar Dossiê (.ZIP) [{len(docs_a4)}]", use_container_width=True, key="btn_prep_zip_a4"):
                        with st.spinner("Empacotando anexos..."):
                            st.session_state["_aba4_zip_pronto_pid"] = d_pdf["proposta_id"]
                            st.session_state["_aba4_zip_pronto_bytes"] = gerar_zip_documentos_proposta(d_pdf["proposta_id"], d_pdf.get("cliente_nome") or "PROPOSTA")
                            st.rerun()
            if ver_par_a4:
                renderizar_visualizador_pdf(pdf_par_a4, titulo=f"Parecer de Enquadramento — {d_pdf.get('cliente_nome') or 'Proposta'}", altura=640)

        # Anexo Georreferenciado (NÃO entra no pacote padrão — impresso/baixado quando solicitado!)
        if d_pdf.get("glebas_kml"):
            st.divider()
            ga_a4 = d_pdf.get("geo_anexo") or {}
            cams_a4 = list(d_pdf.get("camadas_car") or ga_a4.get("camadas_car") or [])
            cod_geo_a4 = ga_a4.get("codigo_anexo") or (f"GEO-{int(d_pdf['proposta_id']):05d}" if d_pdf.get("proposta_id") else "GEO-ANEXO")
            qtd_gl_a4 = len(d_pdf["glebas_kml"])
            area_gl_a4 = round(sum(float(g.get("area_ha") or 0.0) for g in d_pdf["glebas_kml"]), 4)
            st.info(
                f"🛰️ **Anexo Georreferenciado Vinculado ({cod_geo_a4}):** **{qtd_gl_a4} gleba(s)** | **{area_gl_a4:.4f} ha** "
                + (f"| **{len(cams_a4)} camada(s) CAR**. " if cams_a4 else ". ")
                + "Utilize os botões abaixo para baixar o Croqui/Memorial (PDF com UTM) ou os arquivos vetoriais para o banco/SICOR.".replace(".", ",")
            )
            c_g4_1, c_g4_2, c_g4_3 = st.columns(3)
            pdf_geo_a4 = gerar_pdf_bytes(d_pdf, ["CROQUI GEORREFERENCIADO"], empresa_cfg=EMPRESA_ATUAL, taxa_cheia_cfg=TAXA_CHEIA_ATUAL, usar_data_atual=usar_data_hoje_a4)
            c_g4_1.download_button(
                label=f"🖨️ Croqui & Memorial UTM ({cod_geo_a4}) — PDF",
                data=pdf_geo_a4,
                file_name=f"CROQUI_GEO_{cod_geo_a4}_{nome_arquivo_base}.pdf",
                mime="application/pdf",
                type="primary",
                use_container_width=True,
            )
            tem_poly_a4 = any(g.get("tipo", "Polígono") == "Polígono" and len(g.get("coordenadas") or []) >= 3 for g in d_pdf["glebas_kml"])
            if tem_poly_a4:
                shp_a4 = gerar_shapefile_zip_sirgas2000(d_pdf["glebas_kml"], nome_base=f"{cod_geo_a4}_{nome_arquivo_base}")
                c_g4_2.download_button(
                    label="🗺️ Shapefile SICOR (.ZIP SIRGAS 2000)",
                    data=shp_a4,
                    file_name=f"SHAPEFILE_SIRGAS2000_{cod_geo_a4}_{nome_arquivo_base}.zip",
                    mime="application/zip",
                    use_container_width=True,
                )
            else:
                c_g4_2.button("🗺️ Shapefile (.ZIP)", disabled=True, use_container_width=True)

            xlsx_a4 = gerar_excel_vertices_utm(d_pdf["glebas_kml"], dados_proposta=d_pdf)
            c_g4_3.download_button(
                label="📊 Planilha Vértices UTM (.XLSX)",
                data=xlsx_a4,
                file_name=f"VERTICES_UTM_{cod_geo_a4}_{nome_arquivo_base}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )

            c_g4_4, c_g4_5, c_g4_6 = st.columns(3)
            kml_a4_bytes = gerar_kml_completo(d_pdf["glebas_kml"], camadas_car=cams_a4, titulo_doc=f"{cod_geo_a4} — {d_pdf.get('cliente_nome') or 'Regularize'}")
            kmz_a4_bytes = gerar_kmz_google_earth(d_pdf["glebas_kml"], camadas_car=cams_a4, titulo_doc=f"{cod_geo_a4} — {d_pdf.get('cliente_nome') or 'Regularize'}")
            gj_a4_bytes = gerar_geojson_glebas(d_pdf["glebas_kml"], camadas_car=cams_a4, numero_car=d_pdf.get("numero_car") or "", cliente_nome=d_pdf.get("cliente_nome") or "")
            c_g4_4.download_button(
                label=f"🌍 Google Earth (.KML)",
                data=kml_a4_bytes,
                file_name=f"{cod_geo_a4}_{nome_arquivo_base}.kml",
                mime="application/vnd.google-earth.kml+xml",
                use_container_width=True,
            )
            c_g4_5.download_button(
                label="📦 Google Earth (.KMZ)",
                data=kmz_a4_bytes,
                file_name=f"{cod_geo_a4}_{nome_arquivo_base}.kmz",
                mime="application/vnd.google-earth.kmz",
                use_container_width=True,
            )
            c_g4_6.download_button(
                label="🌐 GeoJSON (Portais)",
                data=gj_a4_bytes,
                file_name=f"{cod_geo_a4}_{nome_arquivo_base}.geojson",
                mime="application/geo+json",
                use_container_width=True,
            )
            if st.toggle(f"👁️ Visualizar Croqui & Memorial ({cod_geo_a4}) na Tela (sem baixar)", key=f"tog_prev_geo_a4_{cod_geo_a4}"):
                renderizar_visualizador_pdf(pdf_geo_a4, titulo=f"Croqui & Memorial UTM ({cod_geo_a4})", altura=640)

        # Recibo Anexado (VISÍVEL PARA TODOS — NÃO entra no pacote padrão, impresso só quando solicitado!)
        if d_pdf.get("status_proposta") == "FINALIZADA" and (d_pdf.get("recibo_anexado") or d_pdf.get("data_baixa")):
            st.divider()
            rec_a4 = d_pdf.get("recibo_anexado") or {}
            num_r_a4 = rec_a4.get("numero_recibo") or (f"REC-{int(d_pdf['proposta_id']):05d}" if d_pdf.get("proposta_id") else "RECIBO")
            dt_b_a4 = fmt_dt_brasilia(d_pdf.get("data_baixa"))[:10] if d_pdf.get("data_baixa") else ""
            st.success(
                f"🧾 **Recibo Anexado Disponível ({num_r_a4}):** esta proposta está **FINALIZADA**"
                + (f" com data de baixa em **{pd.to_datetime(d_pdf['data_baixa']).strftime('%d/%m/%Y')}**." if d_pdf.get("data_baixa") else ".")
                + " O recibo não é impresso automaticamente — baixe abaixo somente quando desejar imprimir."
            )
            pdf_recibo_a4 = gerar_pdf_bytes(d_pdf, ["RECIBO DE PAGAMENTO"], empresa_cfg=EMPRESA_ATUAL, taxa_cheia_cfg=TAXA_CHEIA_ATUAL)
            cr4_1, cr4_2 = st.columns([2.2, 1.1])
            cr4_1.download_button(
                label=f"🖨️ Baixar Recibo Anexado ({num_r_a4}) — PDF (P&B)",
                data=pdf_recibo_a4,
                file_name=f"RECIBO_{num_r_a4}_{nome_arquivo_base}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
            if cr4_2.toggle("👁️ Visualizar Recibo PDF", key=f"tog_prev_rec_a4_{num_r_a4}"):
                renderizar_visualizador_pdf(pdf_recibo_a4, titulo=f"Recibo de Pagamento ({num_r_a4})", altura=620)

    renderizar_rodape_navegacao(
        aba_anterior="🧾 3. Ordem de Serviço & LGPD",
        rotulo_ant="Voltar: 3. OS & LGPD",
        aba_proxima="🗂️ 5. Histórico & Cadastros",
        rotulo_prox="Ir para 5. Histórico",
    )


# ----------------------------------------------------------------------------
# ABA 5: HISTÓRICO EM PT-BR & CADASTRO DE CONTABILIDADES
# ----------------------------------------------------------------------------
elif aba_ativa == "🗂️ 5. Histórico & Cadastros":
    st.subheader("🗂️ Histórico de Propostas Salvas")
    if st.session_state.get("_msg_hist_acao"):
        tipo_mh, txt_mh = st.session_state["_msg_hist_acao"]
        if tipo_mh == "ok":
            st.success(txt_mh)
        elif tipo_mh == "warn":
            st.warning(txt_mh)
        else:
            st.error(txt_mh)
        st.session_state["_msg_hist_acao"] = None
    ver_todas_sedes = pode_acessar_todas_unidades()
    sede_u_hist = unidade_usuario_logado()

    f1, f2, f3, f4, f5 = st.columns([1.8, 1.2, 1.1, 1.0, 0.75])
    busca_hist = f1.text_input("Filtrar por Nome ou CPF/CNPJ:", placeholder="")
    if ver_todas_sedes:
        sede_hist = f2.selectbox("Filtrar por Sede:", ["TODAS"] + list(SEDES_REGULARIZE.keys()))
    else:
        sede_hist = f2.selectbox(
            "Unidade / Sede:",
            [sede_u_hist],
            disabled=True,
            help="🔒 Somente Administradores e Supervisores podem visualizar dados das demais unidades do escritório.",
        )

    todas_insts_filtro = set(listas_cat["BANCO"])
    for mp_s in INSTITUICOES_POR_SEDE.values():
        for lst_i in mp_s.values():
            todas_insts_filtro.update(lst_i)
    banco_hist = f3.selectbox("Filtrar por Banco:", ["TODOS"] + ordenar_alfabetico_ptbr(list(todas_insts_filtro)))
    status_hist = f4.selectbox("Status:", ["TODAS", "EM ANDAMENTO", "FINALIZADA"])
    limite_hist = f5.number_input("Máx.", min_value=20, max_value=2000, value=200, step=50)

    ver_todos = tem_permissao("ver_historico_todos")
    if not ver_todas_sedes:
        rot_u_h = (SEDES_REGULARIZE.get(sede_u_hist) or {}).get("rotulo", sede_u_hist)
        if ver_todos:
            st.caption(f"🏢 Exibindo propostas da unidade **{rot_u_h}**. O acesso às demais unidades do escritório é liberado para Administradores e Supervisores.")
        else:
            st.caption(f"🔒 Exibindo apenas as suas propostas na unidade **{rot_u_h}**.")
    elif not ver_todos:
        st.caption("🔒 Exibindo apenas as propostas criadas pelo seu usuário. (Para ver a equipe toda, solicite autorização ao Administrador).")

    sql_hist = text("""
        SELECT p.id, p.data_proposta, c.nome AS cliente, p.cliente_cpf_cnpj AS cpf_cnpj,
               COALESCE(NULLIF(p.sede_regularize, ''), 'MATRIZ — DIVINO (MG)') AS sede_regularize,
               p.banco_destino AS banco, COALESCE(p.banco_municipio, '') AS banco_municipio,
               COALESCE(p.bancos_adicionais, '[]'::jsonb) AS bancos_adicionais, p.tipo_servico AS servico,
               p.item_financiado AS item, p.valor_proposto, p.valor_total_os,
               COALESCE(NULLIF(p.status_proposta, ''), 'EM ANDAMENTO') AS status_proposta,
               p.data_baixa,
               COALESCE(p.historico_pagamento, '[]'::jsonb) AS historico_pagamento,
               COALESCE(p.recibo_anexado, '{}'::jsonb) AS recibo_anexado,
               COALESCE(p.glebas_kml, '[]'::jsonb) AS glebas_kml,
               COALESCE(p.geo_anexo, '{}'::jsonb) AS geo_anexo,
               (SELECT COUNT(*) FROM proposta_documentos pd WHERE pd.proposta_id = p.id) AS qtd_docs,
               COALESCE(p.garantia_real_tipo, '') AS garantia_real_tipo,
               COALESCE(p.data_envio_docs, '') AS data_envio_docs,
               p.ultima_impressao_envio,
               p.criado_por, COALESCE(u_cri.nome, '') AS criado_por_nome, p.criado_em,
               COALESCE(p.atualizado_em, p.criado_em) AS ultima_atualizacao,
               COALESCE(NULLIF(p.atualizado_por, ''), p.criado_por, '') AS atualizado_por,
               COALESCE(u_upd.nome, '') AS atualizado_por_nome
        FROM propostas p
        JOIN clientes c ON c.cpf_cnpj = p.cliente_cpf_cnpj
        LEFT JOIN usuarios_sistema u_cri
               ON LOWER(u_cri.email) = LOWER(p.criado_por)
        LEFT JOIN usuarios_sistema u_upd
               ON LOWER(u_upd.email) = LOWER(COALESCE(NULLIF(p.atualizado_por, ''), p.criado_por))
        WHERE (:busca = '' OR UPPER(c.nome) LIKE :termo OR p.cliente_cpf_cnpj LIKE :termo_num)
          AND (:ver_todas_sedes = TRUE OR COALESCE(NULLIF(p.sede_regularize, ''), 'MATRIZ — DIVINO (MG)') = :sede_usuario)
          AND (:sede = 'TODAS' OR COALESCE(NULLIF(p.sede_regularize, ''), 'MATRIZ — DIVINO (MG)') = :sede)
          AND (
              :banco = 'TODOS'
              OR p.banco_destino = :banco
              OR EXISTS (
                  SELECT 1
                  FROM jsonb_array_elements(COALESCE(p.bancos_adicionais, '[]'::jsonb)) elem_b
                  WHERE elem_b->>'banco' = :banco
              )
          )
          AND (:status = 'TODAS' OR COALESCE(NULLIF(p.status_proposta, ''), 'EM ANDAMENTO') = :status)
          AND (:ver_todos = TRUE OR LOWER(p.criado_por) = :usuario_atual OR LOWER(COALESCE(p.atualizado_por, '')) = :usuario_atual)
        ORDER BY COALESCE(p.atualizado_em, p.criado_em) DESC, p.id DESC
        LIMIT :lim
    """)
    with engine.connect() as conn:
        df_hist = pd.read_sql(
            sql_hist,
            conn,
            params={
                "busca": busca_hist.strip(),
                "termo": f"%{busca_hist.strip().upper()}%",
                "termo_num": f"%{apenas_digitos(busca_hist) or busca_hist.strip()}%",
                "ver_todas_sedes": ver_todas_sedes,
                "sede_usuario": sede_u_hist,
                "sede": sede_hist,
                "banco": banco_hist,
                "status": status_hist,
                "ver_todos": ver_todos,
                "usuario_atual": usuario_atual,
                "lim": int(limite_hist),
            },
        )

    if not df_hist.empty:
        df_exibir = df_hist.copy()
        df_exibir["cpf_cnpj"] = df_exibir["cpf_cnpj"].apply(fmt_doc)
        df_exibir["data_proposta"] = pd.to_datetime(df_exibir["data_proposta"]).dt.strftime("%d/%m/%Y")
        df_exibir["valor_proposto_fmt"] = df_exibir["valor_proposto"].apply(lambda x: fmt_moeda(x))
        df_exibir["valor_total_os_fmt"] = df_exibir["valor_total_os"].apply(lambda x: fmt_moeda(x))
        df_exibir["status_fmt"] = df_exibir["status_proposta"].apply(
            lambda st_v: "✅ FINALIZADA" if str(st_v).upper() == "FINALIZADA" else "⏳ EM ANDAMENTO"
        )
        df_exibir["data_baixa_fmt"] = df_exibir["data_baixa"].apply(
            lambda x: pd.to_datetime(x).strftime("%d/%m/%Y") if pd.notna(x) else ""
        )
        df_exibir["recibo_fmt"] = [
            (r_rec.get("numero_recibo") or f"REC-{int(pid_r):05d}")
            if (str(st_r).upper() == "FINALIZADA" and isinstance(r_rec, dict) and r_rec)
            else ""
            for pid_r, st_r, r_rec in zip(df_exibir["id"], df_exibir["status_proposta"], df_exibir["recibo_anexado"])
        ]
        df_exibir["criado_por_fmt"] = [
            fmt_usuario_historico(em, nm)
            for em, nm in zip(df_exibir["criado_por"], df_exibir["criado_por_nome"])
        ]
        df_exibir["criado_em_fmt"] = df_exibir["criado_em"].apply(fmt_dt_brasilia)
        df_exibir["ultimo_envio_fmt"] = [
            fmt_dt_brasilia(dt_imp) if pd.notna(dt_imp) else str(dt_env or "").strip()
            for dt_imp, dt_env in zip(df_exibir["ultima_impressao_envio"], df_exibir["data_envio_docs"])
        ]
        df_exibir["ultima_atualizacao_fmt"] = df_exibir["ultima_atualizacao"].apply(fmt_dt_brasilia)
        df_exibir["atualizado_por_fmt"] = [
            fmt_usuario_historico(em, nm)
            for em, nm in zip(df_exibir["atualizado_por"], df_exibir["atualizado_por_nome"])
        ]
        df_exibir["geo_fmt"] = [
            f"📎 {len(gl)} gleba(s) | {sum(float(x.get('area_ha') or 0.0) for x in gl):.2f} ha".replace(".", ",")
            if (isinstance(gl, list) and len(gl) > 0)
            else ""
            for gl in df_exibir["glebas_kml"]
        ]
        df_exibir["docs_fmt"] = df_exibir["qtd_docs"].apply(
            lambda q: f"📎 {int(q)} doc(s)" if (pd.notna(q) and int(q) > 0) else ""
        )
        def _fmt_banco_multibanco(b_prin, b_adds):
            bp = str(b_prin or "").strip()
            extras_nomes = [
                str(x.get("banco") or "").strip()
                for x in (b_adds if isinstance(b_adds, list) else [])
                if isinstance(x, dict) and str(x.get("banco") or "").strip()
            ]
            if extras_nomes:
                return f"{bp} (+{len(extras_nomes)}: {', '.join(extras_nomes)})" if bp else ", ".join(extras_nomes)
            return bp

        df_exibir["banco"] = [
            _fmt_banco_multibanco(bp, ba)
            for bp, ba in zip(df_exibir["banco"], df_exibir["bancos_adicionais"])
        ]

        pode_ver_faturamento = eh_admin_ou_supervisor()
        if pode_ver_faturamento:
            colunas_hist_exib = [
                "id", "sede_regularize", "status_fmt", "data_baixa_fmt", "recibo_fmt", "docs_fmt", "geo_fmt",
                "data_proposta", "ultimo_envio_fmt", "cliente", "cpf_cnpj", "banco", "banco_municipio",
                "servico", "item", "garantia_real_tipo", "valor_proposto_fmt", "valor_total_os_fmt",
                "ultima_atualizacao_fmt", "atualizado_por_fmt",
                "criado_por_fmt", "criado_em_fmt",
            ]
        else:
            # Demais usuários visualizam Status, Data de Baixa, Recibo Anexado e Geo (sem coluna Total OS de faturamento)
            colunas_hist_exib = [
                "id", "sede_regularize", "status_fmt", "data_baixa_fmt", "recibo_fmt", "docs_fmt", "geo_fmt",
                "data_proposta", "ultimo_envio_fmt", "cliente", "cpf_cnpj", "banco", "banco_municipio",
                "servico", "item", "garantia_real_tipo", "valor_proposto_fmt",
                "ultima_atualizacao_fmt", "atualizado_por_fmt",
                "criado_por_fmt", "criado_em_fmt",
            ]

        df_tabela = df_exibir[colunas_hist_exib].fillna("").rename(columns={
            "id": "Nº",
            "sede_regularize": "Sede",
            "status_fmt": "Status",
            "data_baixa_fmt": "Data de Baixa",
            "recibo_fmt": "Recibo Anexado",
            "docs_fmt": "Docs Anexos",
            "geo_fmt": "Geo / KML",
            "data_proposta": "Data Inclusão",
            "ultimo_envio_fmt": "Último Envio / Impr.",
            "cliente": "Produtor / Cliente",
            "cpf_cnpj": "CPF/CNPJ",
            "banco": "Banco",
            "banco_municipio": "Município Banco",
            "servico": "Linha / Serviço",
            "item": "Item Financiado",
            "garantia_real_tipo": "Garantia Real",
            "valor_proposto_fmt": "Valor Proposto",
            "valor_total_os_fmt": "Total OS",
            "ultima_atualizacao_fmt": "Última Atualização",
            "atualizado_por_fmt": "Atualizado por",
            "criado_por_fmt": "Criado por",
            "criado_em_fmt": "Criado em",
        })
        st.dataframe(df_tabela, use_container_width=True, hide_index=True)

        c_load, c_exp = st.columns([2, 1])
        op_props = {
            f"{r['cliente']} | #{r['id']} | {pd.to_datetime(r['data_proposta']).strftime('%d/%m/%Y')} {('(' + r['banco'] + ')') if r['banco'] else ''} {fmt_moeda(r['valor_proposto'])}".strip(): int(r["id"])
            for _, r in df_hist.iterrows()
        }
        chaves_props_ord = ordenar_alfabetico_ptbr(list(op_props.keys()))
        prop_sel = c_load.selectbox("Abrir proposta do histórico para editar ou reimprimir:", chaves_props_ord)
        c_load.button(
            "📂 Carregar Proposta Selecionada",
            on_click=cb_carregar_proposta,
            args=(op_props[prop_sel],),
        )

        if tem_permissao("exportar_excel"):
            buf_xlsx = io.BytesIO()
            with pd.ExcelWriter(buf_xlsx, engine="openpyxl") as writer:
                df_tabela.to_excel(writer, index=False, sheet_name="Historico_Propostas")
            c_exp.write("")
            c_exp.write("")
            c_exp.download_button(
                "📥 Exportar Histórico em Excel (.xlsx)",
                data=buf_xlsx.getvalue(),
                file_name="historico_propostas_regularize.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
        else:
            c_exp.caption("🔒 Exportação em Excel restrita ao Admin/Supervisor.")
    else:
        st.info("Nenhuma proposta salva encontrada para os filtros informados.")

    # ========================================================================
    # PROPOSTAS FINALIZADAS & RECIBOS ANEXADOS (VISÍVEL A TODOS)
    # + ABA REGISTRAR PAGAMENTOS / DAR BAIXA (EXCLUSIVA ADMINS E SUPERVISORES)
    # ========================================================================
    if not df_hist.empty:
        st.divider()
        eh_gestor_fin = eh_admin_ou_supervisor()

        def _renderizar_recibos_anexados():
            df_finalizadas = df_hist[df_hist["status_proposta"].str.upper() == "FINALIZADA"].copy()
            if df_finalizadas.empty:
                if eh_gestor_fin:
                    st.info("Nenhuma proposta finalizada para os filtros atuais. Use a aba ao lado para dar baixa e anexar o recibo.")
                else:
                    st.info("Nenhuma proposta finalizada com recibo anexado para os filtros atuais.")
                return

            linhas_fin = []
            op_recibos_fin = {}
            for _, rf in df_finalizadas.iterrows():
                pid_f = int(rf["id"])
                rec_f = rf["recibo_anexado"] if isinstance(rf["recibo_anexado"], dict) else {}
                hp_f = rf["historico_pagamento"] if isinstance(rf["historico_pagamento"], list) else []
                num_rec_f = rec_f.get("numero_recibo") or f"REC-{pid_f:05d}"
                dt_b_f = pd.to_datetime(rf["data_baixa"]).strftime("%d/%m/%Y") if pd.notna(rf["data_baixa"]) else ""
                soma_f = round(sum((parse_moeda_br(x.get("valor")) or 0.0) for x in hp_f if isinstance(x, dict)), 2)
                tot_os_f = float(rf["valor_total_os"] or 0.0)
                tot_pago_f = soma_f if soma_f > 0 else tot_os_f

                item_linha = {
                    "Proposta": f"#{pid_f}",
                    "Recibo": num_rec_f,
                    "Produtor / Cliente": rf["cliente"],
                    "CPF/CNPJ": fmt_doc(rf["cpf_cnpj"]),
                    "Banco": rf["banco"] or "",
                    "Data de Baixa": dt_b_f,
                }
                if eh_gestor_fin:
                    item_linha["Pagamentos"] = len(hp_f)
                    item_linha["Total OS"] = fmt_moeda(tot_os_f, vazio_se_zero=False)
                    item_linha["Total Pago"] = fmt_moeda(tot_pago_f, vazio_se_zero=False)
                    rot_rec = f"{rf['cliente']} | Proposta #{pid_f} | {num_rec_f} | Baixa: {dt_b_f or '—'} | {fmt_moeda(tot_pago_f, vazio_se_zero=False)}"
                else:
                    rot_rec = f"{rf['cliente']} | Proposta #{pid_f} | {num_rec_f} | Baixa: {dt_b_f or '—'}"

                linhas_fin.append(item_linha)
                op_recibos_fin[rot_rec] = pid_f

            st.dataframe(pd.DataFrame(linhas_fin), use_container_width=True, hide_index=True)

            chaves_rec_ord = ordenar_alfabetico_ptbr(list(op_recibos_fin.keys()))
            sel_rec_print = st.selectbox(
                "Selecione uma proposta finalizada para baixar/imprimir o Recibo Anexado:",
                options=chaves_rec_ord,
                key="hist_sel_recibo_anexado",
            )
            pid_rec_sel = op_recibos_fin[sel_rec_print]
            dados_rec_pdf = carregar_dados_proposta_para_recibo(pid_rec_sel)
            if dados_rec_pdf:
                hp_sel = dados_rec_pdf.get("historico_pagamento") or []
                if eh_gestor_fin and hp_sel:
                    st.markdown("**Histórico de Pagamentos desta Proposta:**")
                    st.dataframe(
                        pd.DataFrame([
                            {
                                "Data": pd.to_datetime(p.get("data")).strftime("%d/%m/%Y") if p.get("data") else "",
                                "Forma": p.get("forma", ""),
                                "Valor": fmt_moeda(p.get("valor"), vazio_se_zero=False),
                                "Observação": p.get("observacao", ""),
                                "Registrado por": p.get("registrado_por", ""),
                            }
                            for p in hp_sel if isinstance(p, dict)
                        ]),
                        use_container_width=True,
                        hide_index=True,
                    )

                col_imp_rec, col_vis_rec, col_reab_rec = st.columns([1.8, 1.0, 1.0])
                bytes_rec = None
                num_rec_dl = f"REC-{pid_rec_sel:05d}"
                ver_rec_hist = False
                if tem_permissao("gerar_pdf"):
                    num_rec_dl = (dados_rec_pdf.get("recibo_anexado") or {}).get("numero_recibo") or f"REC-{pid_rec_sel:05d}"
                    nome_cli_dl = re.sub(r"[^A-Za-z0-9_-]+", "_", dados_rec_pdf.get("cliente_nome") or "CLIENTE").strip("_")
                    bytes_rec = gerar_pdf_bytes(
                        dados_rec_pdf,
                        ["RECIBO DE PAGAMENTO"],
                        empresa_cfg=EMPRESA_ATUAL,
                        taxa_cheia_cfg=TAXA_CHEIA_ATUAL,
                    )
                    col_imp_rec.download_button(
                        label=f"🖨️ Baixar Recibo ({num_rec_dl}) — PDF",
                        data=bytes_rec,
                        file_name=f"RECIBO_{num_rec_dl}_{nome_cli_dl}.pdf",
                        mime="application/pdf",
                        type="primary",
                        use_container_width=True,
                    )
                    ver_rec_hist = col_vis_rec.toggle("👁️ Visualizar PDF", value=True, key=f"tog_prev_rec_hist_{pid_rec_sel}")
                else:
                    col_imp_rec.caption("🔒 Seu usuário não tem autorização para gerar PDFs.")

                if eh_admin_sistema():
                    if col_reab_rec.button("↩️ Reabrir Proposta (Admin)", key=f"btn_reabrir_prop_{pid_rec_sel}", use_container_width=True):
                        reabrir_proposta_db(pid_rec_sel)
                        st.session_state["_msg_hist_acao"] = ("ok", f"↩️ Proposta #{pid_rec_sel} reaberta para EM ANDAMENTO.")
                        st.rerun()
                if ver_rec_hist and bytes_rec:
                    renderizar_visualizador_pdf(bytes_rec, titulo=f"Recibo de Pagamento ({num_rec_dl})", altura=620)

        if eh_gestor_fin:
            st.subheader("🧾 Propostas Finalizadas, Recibos Anexados e Pagamentos")
            st.caption(
                "Os recibos anexados ficam visíveis para toda a equipe (impressos apenas quando solicitados). "
                "A aba **Registrar Pagamentos & Finalizar Proposta** é exclusiva para Administradores e Supervisores."
            )

            tab_fin_list, tab_fin_baixa = st.tabs([
                "✅ Propostas Finalizadas (Recibos Anexados)",
                "💰 Registrar Pagamentos & Finalizar Proposta (Dar Baixa)",
            ])

            with tab_fin_list:
                _renderizar_recibos_anexados()

            with tab_fin_baixa:
                sel_prop_baixa = st.selectbox(
                    "Selecione a proposta para lançar pagamentos ou finalizar (dar baixa):",
                    options=chaves_props_ord,
                    key="hist_sel_prop_baixa",
                )
                pid_baixa = op_props[sel_prop_baixa]
                dados_b = carregar_dados_proposta_para_recibo(pid_baixa)
                if dados_b:
                    tot_os_b = float(dados_b.get("valor_total_os") or 0.0)
                    hp_b = list(dados_b.get("historico_pagamento") or [])
                    tot_pago_b = round(sum((parse_moeda_br(x.get("valor")) or 0.0) for x in hp_b if isinstance(x, dict)), 2)
                    saldo_b = max(0.0, round(tot_os_b - tot_pago_b, 2))
                    st_b = dados_b.get("status_proposta") or "EM ANDAMENTO"

                    mb1, mb2, mb3, mb4 = st.columns(4)
                    mb1.metric("Status Atual", "✅ FINALIZADA" if st_b == "FINALIZADA" else "⏳ EM ANDAMENTO")
                    mb2.metric("Valor Total OS", fmt_moeda(tot_os_b, vazio_se_zero=False))
                    mb3.metric("Total Pago", fmt_moeda(tot_pago_b, vazio_se_zero=False))
                    mb4.metric("Saldo Restante", fmt_moeda(saldo_b, vazio_se_zero=False))

                    if hp_b:
                        st.markdown("**📋 Histórico de Pagamentos Lançados:**")
                        st.dataframe(
                            pd.DataFrame([
                                {
                                    "#": idx_hp + 1,
                                    "Data": pd.to_datetime(p.get("data")).strftime("%d/%m/%Y") if p.get("data") else "",
                                    "Forma": p.get("forma", ""),
                                    "Valor": fmt_moeda(p.get("valor"), vazio_se_zero=False),
                                    "Observação": p.get("observacao", ""),
                                    "Registrado por": p.get("registrado_por", ""),
                                }
                                for idx_hp, p in enumerate(hp_b) if isinstance(p, dict)
                            ]),
                            use_container_width=True,
                            hide_index=True,
                        )
                        if eh_admin_sistema():
                            op_rem_p = [
                                f"#{i + 1} — {pd.to_datetime(p.get('data')).strftime('%d/%m/%Y') if p.get('data') else ''} | {fmt_moeda(p.get('valor'), vazio_se_zero=False)} ({p.get('forma', '')})"
                                for i, p in enumerate(hp_b) if isinstance(p, dict)
                            ]
                            crp1, crp2 = st.columns([2.4, 1.0])
                            rem_p_sel = crp1.selectbox("Remover lançamento de pagamento (Admin):", [""] + op_rem_p, key=f"rem_pag_sel_{pid_baixa}")
                            crp2.write("")
                            crp2.write("")
                            if crp2.button("🗑️ Remover Lançamento", key=f"btn_rem_pag_{pid_baixa}", use_container_width=True):
                                if rem_p_sel:
                                    idx_rm_p = int(rem_p_sel.split(" — ", 1)[0].replace("#", "")) - 1
                                    nova_hp = [p for i, p in enumerate(hp_b) if i != idx_rm_p]
                                    salvar_historico_pagamento_db(pid_baixa, nova_hp)
                                    st.session_state["_msg_hist_acao"] = ("ok", f"🗑️ Lançamento removido da Proposta #{pid_baixa}.")
                                    st.rerun()

                    cp_add, cp_fin = st.columns(2)
                    with cp_add:
                        with st.form(f"form_add_pag_prop_{pid_baixa}", clear_on_submit=True):
                            st.markdown("**➕ Lançar Pagamento (Parcial ou Integral)**")
                            dt_pg_in = st.date_input("Data do Pagamento", value=hoje_brasilia(), format="DD/MM/YYYY")
                            val_pg_in = st.text_input(
                                "Valor Pago (R$) *",
                                value=fmt_input_moeda_br(saldo_b if saldo_b > 0 else tot_os_b),
                                placeholder="Ex.: R$ 1.500,00",
                            )
                            frm_pg_in = st.selectbox("Forma de Pagamento", ordenar_alfabetico_ptbr(FORMAS_PAGAMENTO_RECIBO_PADRAO))
                            obs_pg_in = st.text_input("Observação / Comprovante", placeholder="Ex.: Entrada PIX / Parcela 1")
                            if st.form_submit_button("💾 Registrar Pagamento no Histórico", use_container_width=True):
                                val_pg_num = parse_moeda_br(val_pg_in)
                                if not val_pg_num or val_pg_num <= 0:
                                    st.error("❌ Informe um valor de pagamento válido maior que zero.")
                                else:
                                    hp_b.append({
                                        "data": dt_pg_in.isoformat(),
                                        "forma": frm_pg_in,
                                        "valor": val_pg_num,
                                        "observacao": obs_pg_in.strip(),
                                        "registrado_por": usuario_atual,
                                    })
                                    salvar_historico_pagamento_db(pid_baixa, hp_b)
                                    registrar_auditoria(
                                        "REGISTRAR_PAGAMENTO",
                                        f"Proposta #{pid_baixa} | {fmt_moeda(val_pg_num, vazio_se_zero=False)} ({frm_pg_in})",
                                    )
                                    st.session_state["_msg_hist_acao"] = ("ok", f"💰 Pagamento de {fmt_moeda(val_pg_num, vazio_se_zero=False)} registrado na Proposta #{pid_baixa}!")
                                    st.rerun()

                    with cp_fin:
                        with st.form(f"form_finalizar_prop_{pid_baixa}"):
                            st.markdown("**✅ Finalizar Proposta (Dar Baixa & Anexar Recibo)**")
                            dt_b_default = dados_b.get("data_baixa") if isinstance(dados_b.get("data_baixa"), date) else hoje_brasilia()
                            dt_baixa_in = st.date_input("Data de Baixa *", value=dt_b_default, format="DD/MM/YYYY")
                            frm_baixa_in = st.selectbox("Forma de Pagamento da Quitação", ordenar_alfabetico_ptbr(FORMAS_PAGAMENTO_RECIBO_PADRAO))
                            obs_baixa_in = st.text_input("Observação da Baixa / Quitação", placeholder="Ex.: Quitação integral na emissão da minuta")
                            st.caption("Ao finalizar, o sistema gera e anexa automaticamente o Recibo à proposta com a Data de Baixa e o Histórico de Pagamentos (impresso só quando solicitado).")
                            if st.form_submit_button("✅ Finalizar Proposta e Anexar Recibo", type="primary", use_container_width=True):
                                rec_gerado = finalizar_proposta_e_anexar_recibo_db(
                                    pid_baixa,
                                    dt_baixa_in,
                                    forma_padrao=frm_baixa_in,
                                    obs_baixa=obs_baixa_in.strip(),
                                )
                                if rec_gerado:
                                    st.session_state["_msg_hist_acao"] = (
                                        "ok",
                                        f"✅ Proposta #{pid_baixa} FINALIZADA com Data de Baixa em {dt_baixa_in.strftime('%d/%m/%Y')}! "
                                        f"Recibo {rec_gerado['numero_recibo']} anexado automaticamente na aba 'Propostas Finalizadas'.",
                                    )
                                    st.rerun()
        else:
            st.subheader("🧾 Propostas Finalizadas — Recibos Anexados")
            st.caption("Selecione uma proposta finalizada abaixo para baixar ou imprimir o Recibo anexado quando o cliente solicitar.")
            _renderizar_recibos_anexados()

    # ========================================================================
    # ANEXOS DE GEORREFERENCIAMENTO NO HISTÓRICO (BAIXAR .KML OU IMPRIMIR CROQUI PDF)
    # ========================================================================
    if not df_hist.empty:
        df_com_geo = df_hist[df_hist["glebas_kml"].apply(lambda x: isinstance(x, list) and len(x) > 0)].copy()
        if not df_com_geo.empty:
            st.divider()
            with st.expander(f"🛰️ Anexos de Georreferenciamento das Propostas ({len(df_com_geo)} com gleba anexada)", expanded=False):
                st.caption("Baixe o arquivo `.kml` (Google Earth) ou imprima o **Croqui & Memorial Georreferenciado em PDF** somente quando necessário.")
                op_geo_hist = {}
                for _, rg in df_com_geo.iterrows():
                    pid_g = int(rg["id"])
                    gl_list = rg["glebas_kml"]
                    ga_g = rg["geo_anexo"] if isinstance(rg["geo_anexo"], dict) else {}
                    cod_g = ga_g.get("codigo_anexo") or f"GEO-{pid_g:05d}"
                    area_g = sum(float(x.get("area_ha") or 0.0) for x in gl_list)
                    rot_g = f"{rg['cliente']} | Proposta #{pid_g} | {cod_g} | {len(gl_list)} gleba(s) ({area_g:.2f} ha)".replace(".", ",")
                    op_geo_hist[rot_g] = pid_g

                chaves_geo_ord = ordenar_alfabetico_ptbr(list(op_geo_hist.keys()))
                sel_geo_h = st.selectbox("Selecione a proposta com georreferenciamento anexado:", chaves_geo_ord, key="hist_sel_geo_anexo")
                pid_geo_h = op_geo_hist[sel_geo_h]
                dados_geo_h = carregar_dados_proposta_para_recibo(pid_geo_h)
                if dados_geo_h and dados_geo_h.get("glebas_kml"):
                    ga_h = dados_geo_h.get("geo_anexo") or {}
                    cod_h = ga_h.get("codigo_anexo") or f"GEO-{pid_geo_h:05d}"
                    slug_h = re.sub(r"[^A-Za-z0-9_-]+", "_", dados_geo_h.get("cliente_nome") or "CLIENTE").strip("_") or "CLIENTE"
                    kml_h_bytes = (ga_h.get("kml_conteudo") or "").encode("utf-8") or gerar_kml_google_earth(dados_geo_h["glebas_kml"])

                    cg_h1, cg_h2 = st.columns(2)
                    cg_h1.download_button(
                        label=f"🌍 Baixar .KML Anexado ({cod_h})",
                        data=kml_h_bytes,
                        file_name=ga_h.get("nome_arquivo_kml") or f"{cod_h}_{slug_h}.kml",
                        mime="application/vnd.google-earth.kml+xml",
                        use_container_width=True,
                    )
                    if tem_permissao("gerar_pdf"):
                        pdf_geo_h = gerar_pdf_bytes(
                            dados_geo_h,
                            ["CROQUI GEORREFERENCIADO"],
                            empresa_cfg=EMPRESA_ATUAL,
                            taxa_cheia_cfg=TAXA_CHEIA_ATUAL,
                        )
                        cg_h2.download_button(
                            label=f"🖨️ Baixar Croqui & Memorial ({cod_h}) — PDF",
                            data=pdf_geo_h,
                            file_name=f"CROQUI_GEO_{cod_h}_{slug_h}.pdf",
                            mime="application/pdf",
                            type="primary",
                            use_container_width=True,
                        )
                        if st.toggle(f"👁️ Visualizar Croqui & Memorial ({cod_h}) na Tela (sem baixar)", value=True, key=f"tog_prev_geo_hist_{pid_geo_h}"):
                            renderizar_visualizador_pdf(pdf_geo_h, titulo=f"Croqui & Memorial UTM ({cod_h})", altura=620)
                    else:
                        cg_h2.caption("🔒 Impressão de PDF restrita.")

    # ========================================================================
    # EXCLUSÃO DE DADOS DO HISTÓRICO (ACESSO EXCLUSIVO PARA ADMINISTRADORES)
    # ========================================================================
    if eh_admin_sistema() and not df_hist.empty:
        st.divider()
        with st.expander("🗑️ Apagar Dados do Histórico (Acesso Exclusivo de Administradores)", expanded=False):
            st.warning(
                "⚠️ **Atenção (Somente Administradores):** A exclusão remove permanentemente as propostas "
                "selecionadas do banco de dados PostgreSQL e fica registrada no **Log de Auditoria**."
            )

            tab_del_sel, tab_del_lote = st.tabs([
                "🎯 Apagar Propostas Selecionadas",
                "🧹 Limpar por Cliente ou Data Limite",
            ])

            with tab_del_sel:
                with st.form("form_admin_excluir_propostas_sel", clear_on_submit=True):
                    sel_excluir = st.multiselect(
                        "Selecione uma ou mais propostas do histórico para apagar:",
                        options=chaves_props_ord,
                        placeholder="Escolha as propostas que deseja excluir...",
                    )
                    apagar_cli_orfao_1 = st.checkbox(
                        "Também apagar o cadastro do cliente (e imóveis) caso ele não tenha nenhuma outra proposta salva",
                        value=False,
                    )
                    conf_del_1 = st.checkbox("Confirmo que desejo excluir permanentemente a(s) proposta(s) selecionada(s).")
                    senha_adm_del_1 = st.text_input(
                        "🔑 Senha do Administrador (obrigatória para excluir) *",
                        type="password",
                    )
                    if st.form_submit_button("🗑️ Apagar Proposta(s) Selecionada(s)", type="primary", use_container_width=True):
                        if not sel_excluir:
                            st.error("❌ Selecione pelo menos uma proposta para excluir.")
                        elif not conf_del_1:
                            st.error("❌ Marque a caixa de confirmação antes de excluir.")
                        elif not validar_senha_admin(senha_adm_del_1):
                            st.error("❌ Senha do Administrador incorreta! Nenhum dado foi apagado.")
                        else:
                            ids_del = [op_props[k] for k in sel_excluir if k in op_props]
                            n_prop, n_cli = excluir_propostas_historico_db(ids_del, apagar_clientes_orfaos=apagar_cli_orfao_1)
                            msg_ok = f"🗑️ {n_prop} proposta(s) apagada(s) do histórico com sucesso!"
                            if n_cli:
                                msg_ok += f" ({n_cli} cadastro(s) de cliente sem outras propostas também removido(s))."
                            st.session_state["_msg_hist_acao"] = ("ok", msg_ok)
                            st.rerun()

            with tab_del_lote:
                modo_lote = st.radio(
                    "Critério para limpeza em lote:",
                    options=["Por Cliente Específico", "Por Data (até uma data limite)"],
                    horizontal=True,
                    key="adm_hist_modo_lote",
                )

                ids_lote_preview = []
                desc_lote_preview = ""
                if modo_lote == "Por Cliente Específico":
                    clientes_hist_map = {}
                    for _, rh in df_hist.iterrows():
                        rot_cli = f"{rh['cliente']} | {fmt_doc(rh['cpf_cnpj'])}"
                        clientes_hist_map[rot_cli] = str(rh["cpf_cnpj"])
                    cli_del_ord = [""] + ordenar_alfabetico_ptbr(list(clientes_hist_map.keys()))
                    cli_del_sel = st.selectbox(
                        "Selecione o cliente para apagar TODAS as propostas dele no histórico:",
                        options=cli_del_ord,
                        key="adm_hist_cli_del_sel",
                    )
                    if cli_del_sel:
                        cpf_alvo_del = clientes_hist_map[cli_del_sel]
                        with engine.connect() as conn:
                            rows_c_del = conn.execute(
                                text("SELECT id FROM propostas WHERE cliente_cpf_cnpj = :cpf ORDER BY id"),
                                {"cpf": cpf_alvo_del},
                            ).fetchall()
                        ids_lote_preview = [int(r[0]) for r in rows_c_del]
                        desc_lote_preview = f"todas as **{len(ids_lote_preview)} proposta(s)** de **{cli_del_sel}**"
                else:
                    dt_lim_del = st.date_input(
                        "Apagar todas as propostas com data igual ou anterior a:",
                        value=hoje_brasilia() - timedelta(days=30),
                        format="DD/MM/YYYY",
                        key="adm_hist_dt_lim_del",
                    )
                    with engine.connect() as conn:
                        rows_dt_del = conn.execute(
                            text("SELECT id FROM propostas WHERE data_proposta <= :dt ORDER BY id"),
                            {"dt": dt_lim_del},
                        ).fetchall()
                    ids_lote_preview = [int(r[0]) for r in rows_dt_del]
                    desc_lote_preview = f"**{len(ids_lote_preview)} proposta(s)** com data até **{dt_lim_del.strftime('%d/%m/%Y')}**"

                if ids_lote_preview:
                    st.info(f"🔎 Prévia da limpeza: serão removidas {desc_lote_preview}.")
                else:
                    st.caption("Nenhuma proposta encontrada para o critério selecionado.")

                with st.form("form_admin_excluir_propostas_lote", clear_on_submit=True):
                    apagar_cli_orfao_2 = st.checkbox(
                        "Também apagar o cadastro do(s) cliente(s) e imóveis caso não restem outras propostas",
                        value=False,
                    )
                    conf_del_2 = st.checkbox("Confirmo que revisei a prévia acima e desejo apagar esses registros permanentemente.")
                    senha_adm_del_2 = st.text_input(
                        "🔑 Senha do Administrador (obrigatória para confirmar) *",
                        type="password",
                    )
                    if st.form_submit_button("🧹 Confirmar Limpeza do Histórico", type="primary", use_container_width=True):
                        if not ids_lote_preview:
                            st.warning("Não há propostas correspondentes ao critério selecionado.")
                        elif not conf_del_2:
                            st.error("❌ Marque a caixa de confirmação antes de apagar.")
                        elif not validar_senha_admin(senha_adm_del_2):
                            st.error("❌ Senha do Administrador incorreta! Nenhum dado foi apagado.")
                        else:
                            n_prop, n_cli = excluir_propostas_historico_db(ids_lote_preview, apagar_clientes_orfaos=apagar_cli_orfao_2)
                            msg_ok = f"🧹 Limpeza concluída: {n_prop} proposta(s) apagada(s) do histórico!"
                            if n_cli:
                                msg_ok += f" ({n_cli} cadastro(s) de cliente sem outras propostas também removido(s))."
                            st.session_state["_msg_hist_acao"] = ("ok", msg_ok)
                            st.rerun()

    st.divider()
    st.subheader("🏢 Cadastrar Nova Contabilidade")
    if not tem_permissao("cadastrar_contabilidade"):
        st.caption("🔒 Seu usuário não tem autorização para cadastrar novas contabilidades.")
    else:
        with st.form("form_nova_contabilidade", clear_on_submit=True):
            nc1, nc2 = st.columns(2)
            novo_nome_cont = nc1.text_input("Nome do Escritório / Contador")
            novo_cnpj_cont = nc2.text_input("CNPJ (opcional — 14 números)", max_chars=18, placeholder="00.000.000/0000-00")
            if st.form_submit_button("➕ Salvar Contabilidade"):
                ok_cnpj_c, msg_cnpj_c, dig_cnpj_c = validar_cpf_cnpj(novo_cnpj_cont, permitir_vazio=True, somente_cnpj=True)
                if not novo_nome_cont.strip():
                    st.warning("Informe o nome da contabilidade.")
                elif not ok_cnpj_c:
                    st.error(f"❌ {msg_cnpj_c}")
                else:
                    with engine.begin() as conn:
                        conn.execute(
                            text("""
                                INSERT INTO contabilidades (nome, cnpj)
                                VALUES (:n, :c)
                                ON CONFLICT (nome) DO UPDATE SET cnpj = EXCLUDED.cnpj
                            """),
                            {"n": novo_nome_cont.strip(), "c": fmt_doc(dig_cnpj_c) if dig_cnpj_c else ""},
                        )
                    carregar_listas_auxiliares.clear()
                    st.success(f"✅ Contabilidade '{novo_nome_cont.strip()}' cadastrada com sucesso!")
                    st.rerun()

    renderizar_rodape_navegacao(
        aba_anterior="📋 1. Nova Proposta & Cliente",
        rotulo_ant="Voltar para 1. Proposta",
    )


# ----------------------------------------------------------------------------
# ABA 6: PAINEL DO ADMINISTRADOR (ÍCONES INTERATIVOS DE USUÁRIOS ATIVOS + SENHA)
# ----------------------------------------------------------------------------
elif aba_ativa == "🔐 6. Administração (Usuários)" and eh_admin_painel:
    st.subheader("🔐 Administração de Usuários e Autorizações")

    # ========================================================================
    # DESBLOQUEIO DO PAINEL POR SENHA DO ADMINISTRADOR
    # (Permite clicar direto nos ícones ✅ Ativo / ⛔ Desativado e gerenciar tudo!)
    # ========================================================================
    painel_liberado = bool(st.session_state.get("admin_painel_liberado", False))
    with st.container(border=True):
        if painel_liberado:
            c_st1, c_st2 = st.columns([3.5, 1.0])
            c_st1.success(
                "🔓 **Painel Administrativo Desbloqueado!** Agora você pode clicar diretamente nos ícones "
                "**✅ Ativo / ⛔ Desativado** para ligar ou bloquear qualquer usuário na hora, além de criar e editar autorizações."
            )
            c_st2.write("")
            if c_st2.button("🔒 Bloquear Painel", use_container_width=True):
                st.session_state["admin_painel_liberado"] = False
                st.rerun()
        else:
            st.info(
                "🛡️ **Proteção por Senha do Administrador:** Para ativar/desativar usuários clicando nos ícones, "
                "adicionar novos acessos ou alterar autorizações, informe a **Senha do Administrador** abaixo."
            )
            with st.form("form_desbloquear_painel_admin", clear_on_submit=True):
                cu1, cu2 = st.columns([3, 1.2])
                senha_unlock = cu1.text_input(
                    "🔑 Senha do Administrador",
                    type="password",
                    placeholder="Digite sua senha de Administrador e clique em Desbloquear",
                    label_visibility="collapsed",
                )
                if cu2.form_submit_button("🔓 Desbloquear Painel", type="primary", use_container_width=True):
                    if validar_senha_admin(senha_unlock):
                        st.session_state["admin_painel_liberado"] = True
                        st.toast("🔓 Painel Administrativo desbloqueado!")
                        st.rerun()
                    else:
                        st.error("❌ Senha do Administrador incorreta.")

    if st.session_state.get("_msg_admin_acao"):
        tipo_m, txt_m = st.session_state["_msg_admin_acao"]
        if tipo_m == "ok":
            st.success(txt_m)
        elif tipo_m == "warn":
            st.warning(txt_m)
        else:
            st.error(txt_m)
        st.session_state["_msg_admin_acao"] = None

    # Carregar usuários diretamente do PostgreSQL
    with engine.connect() as conn:
        df_users = pd.read_sql(
            text("""
                SELECT email, nome, perfil, ativo, permissoes,
                       COALESCE(NULLIF(sede_unidade, ''), 'MATRIZ — DIVINO (MG)') AS sede_unidade,
                       criado_por, criado_em, atualizado_em, ultimo_acesso
                FROM usuarios_sistema
                ORDER BY LOWER(email)
            """),
            conn,
        )

    # Métricas rápidas no topo
    agora_utc = datetime.now(timezone.utc)
    total_u = len(df_users)
    ativos_u = 0
    inativos_u = 0
    online_u = 0
    registros_u = []

    for _, ru in df_users.iterrows():
        email_u = str(ru["email"]).strip().lower()
        eh_m = eh_admin_master(email_u)
        esta_ativo = True if eh_m else bool(ru["ativo"])
        if esta_ativo:
            ativos_u += 1
        else:
            inativos_u += 1

        ult_acesso = ru.get("ultimo_acesso")
        esta_online = False
        ult_txt = "Ainda não acessou"
        if pd.notna(ult_acesso):
            dt_u = pd.to_datetime(ult_acesso)
            if dt_u.tzinfo is None:
                dt_u = dt_u.tz_localize("UTC")
            diff_min = (agora_utc - dt_u.to_pydatetime()).total_seconds() / 60.0
            if diff_min <= float(SISTEMA_ATUAL.get("minutos_online", 10)):
                esta_online = True
                online_u += 1
            dt_br = dt_u.astimezone(FUSO_BRASILIA)
            ult_txt = dt_br.strftime("%d/%m/%Y %H:%M")

        p_dict = ru["permissoes"] if isinstance(ru["permissoes"], dict) else {}
        perms_ativas = [
            k.replace("_", " ").title()
            for k in PERMISSOES_DESCRICAO.keys()
            if (eh_m or ru["perfil"] == "ADMIN" or p_dict.get(k, False))
        ]
        sede_u_reg = normalizar_sede_unidade(ru.get("sede_unidade"))
        registros_u.append({
            "email": email_u,
            "nome": ru["nome"] or email_u.split("@")[0].title(),
            "perfil": ru["perfil"],
            "eh_master": eh_m,
            "ativo": esta_ativo,
            "online": esta_online,
            "ultimo_acesso_txt": ult_txt,
            "sede_unidade": sede_u_reg,
            "perms_resumo": ", ".join(perms_ativas) if perms_ativas else "Nenhuma",
        })

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("👥 Total de Usuários", total_u)
    m2.metric("✅ Usuários Ativos", ativos_u)
    m3.metric("⛔ Desativados", inativos_u)
    m4.metric("🟢 Online Agora", online_u)

    # ========================================================================
    # LISTA INTERATIVA DE USUÁRIOS (ÍCONES ✅ ATIVO / ⛔ DESATIVADO CLICÁVEIS!)
    # ========================================================================
    st.markdown("#### 👥 Usuários Cadastrados — Clique no ícone de Status para Ativar ou Desativar")
    if not registros_u:
        st.info("Nenhum usuário cadastrado ainda.")
    else:
        with st.container(border=True):
            h1, h2, h3, h4, h5 = st.columns([1.25, 2.3, 1.35, 2.6, 0.95])
            h1.markdown("**Status (Clique)**")
            h2.markdown("**Usuário / Presença**")
            h3.markdown("**Perfil**")
            h4.markdown("**Autorizações Liberadas**")
            h5.markdown("**Ação**")
            st.divider()

            def _cb_selecionar_usuario_edicao(email_escolhido):
                st.session_state["adm_edit_sel"] = email_escolhido

            for idx_u, r in enumerate(registros_u):
                c_st, c_usr, c_prf, c_prm, c_ed = st.columns([1.25, 2.3, 1.35, 2.6, 0.95])

                # 1. Ícone/Botão clicável de Status (Ativo / Desativado)
                eh_conta_admin_protegida = (r["perfil"] == "ADMIN") and (not eh_master_painel)
                if r["eh_master"]:
                    c_st.button(
                        "👑 Ativo",
                        key=f"btn_status_u_{idx_u}_{r['email']}",
                        disabled=True,
                        help="Conta Admin Master sempre ativa e protegida.",
                        use_container_width=True,
                    )
                elif eh_conta_admin_protegida:
                    c_st.button(
                        "🛡️ Ativo" if r["ativo"] else "⛔ Inativo",
                        key=f"btn_status_u_{idx_u}_{r['email']}",
                        disabled=True,
                        help="Somente o Admin Master pode alterar o status de outro Administrador.",
                        use_container_width=True,
                    )
                else:
                    label_st = "✅ Ativo" if r["ativo"] else "⛔ Desativado"
                    help_st = (
                        "Clique para DESATIVAR (bloquear login) deste usuário."
                        if r["ativo"]
                        else "Clique para ATIVAR (liberar login) deste usuário."
                    )
                    if c_st.button(
                        label_st,
                        key=f"btn_status_u_{idx_u}_{r['email']}",
                        help=help_st,
                        use_container_width=True,
                    ):
                        if not painel_liberado:
                            st.session_state["_msg_admin_acao"] = (
                                "warn",
                                "🔒 Digite a **Senha do Administrador** no topo da Aba 6 e clique em **🔓 Desbloquear Painel** para ativar ou desativar usuários pelos ícones.",
                            )
                            st.rerun()
                        else:
                            ok, msg_res = alternar_status_usuario_db(r["email"], not r["ativo"])
                            st.session_state["_msg_admin_acao"] = ("ok" if ok else "err", msg_res)
                            st.toast(msg_res)
                            st.rerun()

                # 2. Nome, e-mail e indicador online / último acesso
                badge_presenca = "🟢 **Online agora**" if r["online"] else f"⚪ Acesso: {r['ultimo_acesso_txt']}"
                c_usr.markdown(f"**{r['nome']}**  \n`{r['email']}`  \n{badge_presenca}")

                # 3. Perfil + Unidade / Escopo de Acesso
                rot_p = "👑 ADMIN MASTER" if r["eh_master"] else f"🛡️ {r['perfil']}"
                rot_sede_r = (SEDES_REGULARIZE.get(r["sede_unidade"]) or {}).get("rotulo", r["sede_unidade"])
                if r["eh_master"] or r["perfil"] in ("ADMIN", "SUPERVISOR"):
                    badge_unid = f"🌐 Todas as unidades  \n*(Base: {rot_sede_r})*"
                else:
                    badge_unid = f"🏢 {rot_sede_r}"
                c_prf.markdown(f"**{rot_p}**  \n{badge_unid}")

                # 4. Autorizações resumidas
                c_prm.caption(r["perms_resumo"])

                # 5. Botão rápido para abrir no editor abaixo
                c_ed.button(
                    "⚙️ Editar",
                    key=f"btn_editar_u_{idx_u}_{r['email']}",
                    on_click=_cb_selecionar_usuario_edicao,
                    args=(r["email"],),
                    use_container_width=True,
                )

                if idx_u < len(registros_u) - 1:
                    st.markdown("<hr style='margin:6px 0; border:none; border-top:1px solid #E2E8F0;'>", unsafe_allow_html=True)

    st.divider()
    col_add_u, col_edit_u = st.columns(2)

    # ========================================================================
    # BLOCO A: ADICIONAR NOVO USUÁRIO (SOMENTE ADMIN COM SENHA)
    # ========================================================================
    with col_add_u:
        st.markdown("### ➕ Adicionar Novo Usuário")
        perfis_disponiveis_add = [
            k for k in PERFIS_AUTORIZACAO.keys()
            if (eh_master_painel or k != "ADMIN")
        ]
        perfis_ord_chaves = ordenar_alfabetico_ptbr(perfis_disponiveis_add)
        perfil_novo = st.selectbox(
            "Perfil de Autorização do Novo Usuário",
            options=perfis_ord_chaves,
            format_func=lambda k: f"{k} — {PERFIS_AUTORIZACAO[k]['rotulo']}",
            index=perfis_ord_chaves.index("ATENDENTE"),
            key="adm_novo_perfil",
        )
        perms_modelo_novo = dict(PERFIS_AUTORIZACAO[perfil_novo]["permissoes"])

        with st.form("form_adm_add_usuario", clear_on_submit=True):
            novo_nome_u = st.text_input("Nome completo do usuário *")
            novo_email_u = st.text_input("E-mail de acesso *").strip().lower()
            nova_sede_u = st.selectbox(
                "🏢 Unidade / Sede do Usuário *",
                options=list(SEDES_REGULARIZE.keys()),
                format_func=lambda k: SEDES_REGULARIZE[k]["rotulo"],
                help="Define a unidade base do colaborador. Perfis ADMIN e SUPERVISOR têm acesso a todas as unidades automaticamente.",
            )
            nova_senha_u = st.text_input("Senha inicial do usuário *", type="password")
            nova_senha_u2 = st.text_input("Confirmar senha inicial *", type="password")

            st.markdown("**Autorizações que serão liberadas para este usuário:**")
            perms_escolhidas_novo = {}
            for chave_p, desc_p in PERMISSOES_DESCRICAO.items():
                val_def = bool(perms_modelo_novo.get(chave_p, False))
                if perfil_novo == "ADMIN":
                    st.checkbox(desc_p, value=True, disabled=True, key=f"adm_new_p_{perfil_novo}_{chave_p}")
                    perms_escolhidas_novo[chave_p] = True
                elif chave_p == "gerenciar_usuarios" and not eh_master_painel:
                    st.checkbox(desc_p + " (somente Admin Master)", value=False, disabled=True, key=f"adm_new_p_{perfil_novo}_{chave_p}")
                    perms_escolhidas_novo[chave_p] = False
                elif chave_p == "aplicar_desconto_os" and perfil_novo not in ("ADMIN", "SUPERVISOR"):
                    st.checkbox(desc_p + " (somente Admin e Supervisor)", value=False, disabled=True, key=f"adm_new_p_{perfil_novo}_{chave_p}")
                    perms_escolhidas_novo[chave_p] = False
                else:
                    perms_escolhidas_novo[chave_p] = st.checkbox(
                        desc_p,
                        value=val_def,
                        key=f"adm_new_p_{perfil_novo}_{chave_p}",
                    )

            st.divider()
            if painel_liberado:
                senha_admin_add = ""
                st.caption("🔓 Painel já desbloqueado pela Senha do Administrador nesta sessão.")
            else:
                senha_admin_add = st.text_input(
                    "🔑 Senha do Administrador (obrigatória para liberar cadastro) *",
                    type="password",
                )
            btn_criar_u = st.form_submit_button("✅ Criar Usuário e Liberar Autorizações", type="primary", use_container_width=True)

            if btn_criar_u:
                autorizado_add = painel_liberado or validar_senha_admin(senha_admin_add)
                if not autorizado_add:
                    st.error("❌ Senha do Administrador incorreta! Operação bloqueada.")
                elif not novo_nome_u.strip() or not novo_email_u or "@" not in novo_email_u:
                    st.error("❌ Informe um Nome e um E-mail válido.")
                elif len(nova_senha_u) < 4:
                    st.error("❌ A senha inicial do usuário deve ter pelo menos 4 caracteres.")
                elif nova_senha_u != nova_senha_u2:
                    st.error("❌ A confirmação da senha inicial não confere.")
                else:
                    st.session_state["admin_painel_liberado"] = True
                    if perfil_novo == "ADMIN":
                        perms_finais = {k: True for k in PERMISSOES_DESCRICAO}
                    else:
                        perms_finais = perms_escolhidas_novo
                    with engine.begin() as conn:
                        ja_existe = conn.execute(
                            text("SELECT 1 FROM usuarios_sistema WHERE LOWER(email) = :e"),
                            {"e": novo_email_u},
                        ).first()
                        if ja_existe:
                            st.error(f"❌ Já existe um usuário cadastrado com o e-mail '{novo_email_u}'. Use o painel ao lado para editá-lo.")
                        else:
                            conn.execute(
                                text("""
                                    INSERT INTO usuarios_sistema (
                                        email, nome, senha_hash, perfil, ativo, permissoes, sede_unidade, criado_por
                                    ) VALUES (
                                        :e, :n, :sh, :perf, TRUE, CAST(:perms AS jsonb), :sede_u, :cp
                                    )
                                """),
                                {
                                    "e": novo_email_u,
                                    "n": novo_nome_u.strip(),
                                    "sh": gerar_hash_senha(nova_senha_u),
                                    "perf": perfil_novo,
                                    "perms": json.dumps(perms_finais, ensure_ascii=False),
                                    "sede_u": nova_sede_u,
                                    "cp": usuario_atual,
                                },
                            )
                            registrar_senha_no_cofre(
                                conn,
                                novo_email_u,
                                novo_nome_u.strip(),
                                nova_senha_u,
                                usuario_atual,
                                origem="Criação de usuário",
                            )
                            registrar_auditoria("CRIAR_USUARIO", f"{novo_email_u} | Perfil: {perfil_novo} | Unidade: {nova_sede_u}")
                            st.session_state["_msg_admin_acao"] = ("ok", f"✅ Usuário '{novo_nome_u.strip()}' ({novo_email_u}) criado com sucesso!")
                            st.rerun()

    # ========================================================================
    # BLOCO B: LIBERAR/EDITAR AUTORIZAÇÕES, SENHA OU STATUS DE USUÁRIO
    # ========================================================================
    with col_edit_u:
        st.markdown("### 🛡️ Gerenciar Autorizações e Senha de Usuário")
        if df_users.empty:
            st.caption("Cadastre o primeiro usuário ao lado.")
        else:
            lista_emails_u = ordenar_alfabetico_ptbr(df_users["email"].tolist())
            if st.session_state.get("adm_edit_sel") not in lista_emails_u:
                st.session_state["adm_edit_sel"] = lista_emails_u[0]
            email_sel = st.selectbox("Selecione o usuário para configurar:", lista_emails_u, key="adm_edit_sel")
            u_edit = carregar_usuario_db(email_sel)

            if u_edit:
                eh_sel_master = u_edit["eh_master"]
                eh_sel_admin_restrito = (eh_sel_master or u_edit["perfil"] == "ADMIN") and (not eh_master_painel)
                if eh_sel_admin_restrito:
                    st.warning("👑 **Acesso restrito ao Admin Master:** Somente o Administrador Master pode editar contas ADMIN ou ADMIN MASTER.")
                elif eh_sel_master:
                    st.info("👑 **Conta ADMIN MASTER:** protegida contra desativação, exclusão ou remoção de permissões. Você pode alterar o nome ou redefinir a senha abaixo.")

                if eh_sel_admin_restrito:
                    op_perfis = [u_edit["perfil"]]
                else:
                    op_perfis = ordenar_alfabetico_ptbr([
                        k for k in PERFIS_AUTORIZACAO.keys()
                        if (eh_master_painel or k != "ADMIN")
                    ])
                idx_p_u = op_perfis.index(u_edit["perfil"]) if u_edit["perfil"] in op_perfis else op_perfis.index("PERSONALIZADO")
                perfil_edit = st.selectbox(
                    "Alterar Perfil Base (atualiza as sugestões abaixo):",
                    options=op_perfis,
                    index=idx_p_u,
                    format_func=lambda k: f"{k} — {PERFIS_AUTORIZACAO[k]['rotulo']}",
                    key=f"adm_edit_perf_{email_sel}",
                    disabled=(eh_sel_master or eh_sel_admin_restrito),
                )
                usar_modelo_perfil = (not eh_sel_master) and (perfil_edit != u_edit["perfil"])
                perms_base_edit = (
                    dict(PERFIS_AUTORIZACAO[perfil_edit]["permissoes"])
                    if usar_modelo_perfil
                    else dict(u_edit["permissoes"])
                )

                with st.form(f"form_adm_edit_u_{email_sel}_{u_edit['ativo']}_{u_edit['sede_unidade']}"):
                    edit_nome = st.text_input("Nome do usuário", value=u_edit["nome"], key=f"adm_ed_nome_{email_sel}")
                    op_sedes_ed = list(SEDES_REGULARIZE.keys())
                    idx_sede_u = op_sedes_ed.index(u_edit["sede_unidade"]) if u_edit["sede_unidade"] in op_sedes_ed else 0
                    edit_sede_u = st.selectbox(
                        "🏢 Unidade / Sede do Usuário",
                        options=op_sedes_ed,
                        index=idx_sede_u,
                        format_func=lambda k: SEDES_REGULARIZE[k]["rotulo"],
                        disabled=eh_sel_admin_restrito,
                        key=f"adm_ed_sede_{email_sel}_{u_edit['sede_unidade']}",
                        help="Usuários comuns (Atendente, Consulta, Personalizado) visualizam somente os dados da unidade escolhida. Admins e Supervisores acessam todas as unidades.",
                    )
                    edit_ativo = st.checkbox(
                        "Usuário ATIVO (desmarque para bloquear o login)",
                        value=True if eh_sel_master else u_edit["ativo"],
                        disabled=(eh_sel_master or eh_sel_admin_restrito),
                        key=f"adm_ed_ativo_{email_sel}_{u_edit['ativo']}",
                    )
                    edit_nova_senha = st.text_input(
                        "Redefinir senha deste usuário (deixe em branco para manter a senha atual)",
                        type="password",
                    )

                    st.markdown("**Tipos de Autorizações Liberadas:**")
                    perms_edit_marcadas = {}
                    for chave_p, desc_p in PERMISSOES_DESCRICAO.items():
                        trava_admin = eh_sel_master or (perfil_edit == "ADMIN")
                        val_atual = True if trava_admin else bool(perms_base_edit.get(chave_p, False))
                        if trava_admin:
                            st.checkbox(desc_p, value=True, disabled=True, key=f"adm_ed_{email_sel}_{perfil_edit}_{chave_p}")
                            perms_edit_marcadas[chave_p] = True
                        elif chave_p == "aplicar_desconto_os" and perfil_edit not in ("ADMIN", "SUPERVISOR"):
                            st.checkbox(desc_p + " (somente Admin e Supervisor)", value=False, disabled=True, key=f"adm_ed_{email_sel}_{perfil_edit}_{chave_p}")
                            perms_edit_marcadas[chave_p] = False
                        else:
                            perms_edit_marcadas[chave_p] = st.checkbox(
                                desc_p,
                                value=val_atual,
                                key=f"adm_ed_{email_sel}_{perfil_edit}_{chave_p}",
                            )

                    st.divider()
                    if painel_liberado:
                        senha_admin_edit = ""
                        st.caption("🔓 Painel já desbloqueado pela Senha do Administrador nesta sessão.")
                    else:
                        senha_admin_edit = st.text_input(
                            "🔑 Senha do Administrador (obrigatória para salvar alterações) *",
                            type="password",
                        )
                    btn_salvar_u = st.form_submit_button("💾 Salvar Alterações e Autorizações", type="primary", use_container_width=True)

                    if btn_salvar_u:
                        autorizado_edit = painel_liberado or validar_senha_admin(senha_admin_edit)
                        if eh_sel_admin_restrito:
                            st.error("⛔ Somente o Admin Master pode alterar contas ADMIN ou ADMIN MASTER.")
                        elif not autorizado_edit:
                            st.error("❌ Senha do Administrador incorreta! Nenhuma alteração foi salva.")
                        elif email_sel == usuario_atual and (not edit_ativo or not perms_edit_marcadas.get("gerenciar_usuarios")):
                            st.error("❌ Você não pode desativar ou remover o acesso de Administrador do seu próprio usuário logado.")
                        elif edit_nova_senha and len(edit_nova_senha) < 4:
                            st.error("❌ A nova senha deve ter pelo menos 4 caracteres.")
                        else:
                            st.session_state["admin_painel_liberado"] = True
                            if eh_sel_master:
                                perfil_gravar = "ADMIN"
                                ativo_gravar = True
                                perms_gravar = {k: True for k in PERMISSOES_DESCRICAO}
                            else:
                                perfil_gravar = perfil_edit
                                ativo_gravar = bool(edit_ativo)
                                perms_gravar = perms_edit_marcadas
                                if perfil_edit != "ADMIN" and perms_edit_marcadas != PERFIS_AUTORIZACAO[perfil_edit]["permissoes"]:
                                    perfil_gravar = "PERSONALIZADO"

                            with engine.begin() as conn:
                                if edit_nova_senha:
                                    conn.execute(
                                        text("""
                                            UPDATE usuarios_sistema SET
                                                nome = :n,
                                                senha_hash = :sh,
                                                perfil = :perf,
                                                ativo = :at,
                                                permissoes = CAST(:perms AS jsonb),
                                                sede_unidade = :sede_u,
                                                atualizado_em = NOW()
                                            WHERE LOWER(email) = :e
                                        """),
                                        {
                                            "n": edit_nome.strip(),
                                            "sh": gerar_hash_senha(edit_nova_senha),
                                            "perf": perfil_gravar,
                                            "at": ativo_gravar,
                                            "perms": json.dumps(perms_gravar, ensure_ascii=False),
                                            "sede_u": edit_sede_u,
                                            "e": email_sel.lower(),
                                        },
                                    )
                                    registrar_senha_no_cofre(
                                        conn,
                                        email_sel,
                                        edit_nome.strip(),
                                        edit_nova_senha,
                                        usuario_atual,
                                        origem="Redefinição pelo Admin",
                                    )
                                else:
                                    conn.execute(
                                        text("""
                                            UPDATE usuarios_sistema SET
                                                nome = :n,
                                                perfil = :perf,
                                                ativo = :at,
                                                permissoes = CAST(:perms AS jsonb),
                                                sede_unidade = :sede_u,
                                                atualizado_em = NOW()
                                            WHERE LOWER(email) = :e
                                        """),
                                        {
                                            "n": edit_nome.strip(),
                                            "perf": perfil_gravar,
                                            "at": ativo_gravar,
                                            "perms": json.dumps(perms_gravar, ensure_ascii=False),
                                            "sede_u": edit_sede_u,
                                            "e": email_sel.lower(),
                                        },
                                    )
                            limpar_cache_form_admin_usuario(email_sel)
                            registrar_auditoria("EDITAR_USUARIO", f"{email_sel} | Perfil: {perfil_gravar} | Unidade: {edit_sede_u} | Ativo: {ativo_gravar}" + (" | Senha redefinida" if edit_nova_senha else ""))
                            st.session_state["_msg_admin_acao"] = ("ok", f"✅ Dados e autorizações de '{email_sel}' atualizados com sucesso!")
                            st.rerun()

                if (not eh_sel_master) and (not eh_sel_admin_restrito) and (email_sel != usuario_atual):
                    with st.expander(f"🗑️ Excluir permanentemente o usuário {email_sel}"):
                        with st.form(f"form_del_u_{email_sel}", clear_on_submit=True):
                            st.warning("Atenção: o histórico de propostas criadas por este usuário será mantido, mas o login dele será removido.")
                            senha_admin_del = st.text_input("🔑 Senha do Administrador para confirmar exclusão *", type="password")
                            if st.form_submit_button("🗑️ Confirmar Exclusão do Usuário"):
                                if validar_senha_admin(senha_admin_del):
                                    with engine.begin() as conn:
                                        conn.execute(
                                            text("DELETE FROM usuarios_sistema WHERE LOWER(email) = :e"),
                                            {"e": email_sel.lower()},
                                        )
                                    limpar_cache_form_admin_usuario(email_sel)
                                    registrar_auditoria("EXCLUIR_USUARIO", f"{email_sel}")
                                    st.session_state["_msg_admin_acao"] = ("ok", f"🗑️ Usuário '{email_sel}' excluído permanentemente.")
                                    st.rerun()
                                else:
                                    st.error("❌ Senha do Administrador incorreta.")


# ----------------------------------------------------------------------------
# ABA 7: CONFIGURAÇÕES DO SISTEMA — EXCLUSIVA DO ADMIN MASTER
#        Nenhum outro perfil (nem mesmo ADMIN comum) consegue visualizar ou
#        alterar qualquer configuração desta página.
# ----------------------------------------------------------------------------
elif aba_ativa == "⚙️ 7. Configurações do Sistema":
    if not eh_admin_master(usuario_atual):
        st.error("⛔ Acesso negado: somente o **ADMIN MASTER** pode acessar ou alterar as Configurações do Sistema.")
        st.stop()

    st.subheader("⚙️ Configurações Globais do Sistema — Exclusivo ADMIN MASTER")
    st.caption(
        "Todas as alterações feitas aqui são salvas no PostgreSQL (Supabase) e aplicadas imediatamente "
        "na tela e em todos os 24 documentos PDF para toda a equipe — sem precisar alterar código no GitHub."
    )

    # Desbloqueio exclusivo por SENHA DO ADMIN MASTER (rejeita senhas de ADMIN comum!)
    master_liberado = bool(st.session_state.get("admin_master_config_liberado", False))
    with st.container(border=True):
        if master_liberado:
            cm1, cm2 = st.columns([3.5, 1.0])
            cm1.success(
                "👑 **Configurações do Sistema Desbloqueadas (Admin Master):** você pode alterar dados da empresa, "
                "honorários, parâmetros globais, listas, linhas de crédito e consultar a auditoria."
            )
            cm2.write("")
            if cm2.button("🔒 Bloquear Config.", key="btn_bloquear_cfg_master", use_container_width=True):
                st.session_state["admin_master_config_liberado"] = False
                st.rerun()
        else:
            st.warning(
                "🔐 **Área Restrita ao ADMIN MASTER:** Digite a **Senha do Administrador Master** abaixo para liberar "
                "a edição das configurações do sistema. (Senhas de administradores comuns não funcionam aqui.)"
            )
            with st.form("form_desbloquear_master_cfg", clear_on_submit=True):
                cu1, cu2 = st.columns([3, 1.3])
                senha_m = cu1.text_input(
                    "Senha do Admin Master",
                    type="password",
                    placeholder="Digite a Senha do Administrador Master",
                    label_visibility="collapsed",
                )
                if cu2.form_submit_button("👑 Desbloquear Sistema", type="primary", use_container_width=True):
                    if validar_senha_admin_master(senha_m):
                        st.session_state["admin_master_config_liberado"] = True
                        registrar_auditoria("DESBLOQUEIO_CONFIG_SISTEMA", "Painel de Configurações do Sistema desbloqueado pelo Admin Master")
                        st.toast("👑 Configurações do Sistema desbloqueadas!")
                        st.rerun()
                    else:
                        st.error("❌ Senha inválida! Informe a senha de uma conta ADMIN MASTER.")

    if st.session_state.get("_msg_cfg_master"):
        tipo_cm, txt_cm = st.session_state["_msg_cfg_master"]
        if tipo_cm == "ok":
            st.success(txt_cm)
        elif tipo_cm == "warn":
            st.warning(txt_cm)
        else:
            st.error(txt_cm)
        st.session_state["_msg_cfg_master"] = None

    sub_emp, sub_par, sub_lst, sub_cofre, sub_seg, sub_aud = st.tabs([
        "🏢 Dados da Empresa & PDFs",
        "💰 Honorários & Parâmetros",
        "📚 Listas & Linhas de Crédito",
        "🔐 Cofre de Senhas",
        "👑 Admins Master & Banco",
        "📜 Log de Auditoria",
    ])

    # ========================================================================
    # SUB-ABA 7.1: DADOS DA EMPRESA & PDFs
    # ========================================================================
    with sub_emp:
        st.markdown("#### 🏢 Dados Institucionais da Regularize (Tela e 24 PDFs)")
        with st.form("form_cfg_empresa_master"):
            e1, e2 = st.columns(2)
            cfg_nome_fant = e1.text_input("Nome Fantasia", value=EMPRESA_ATUAL["nome_fantasia"], disabled=not master_liberado)
            cfg_razao = e2.text_input("Razão Social", value=EMPRESA_ATUAL["razao_social"], disabled=not master_liberado)

            e3, e4 = st.columns(2)
            cfg_cnpj = e3.text_input("CNPJ (14 números)", value=EMPRESA_ATUAL["cnpj"], max_chars=18, disabled=not master_liberado)
            cfg_email = e4.text_input("E-mail Institucional", value=EMPRESA_ATUAL["email"], disabled=not master_liberado)

            cfg_end = st.text_input("Endereço Completo (aparece no Termo LGPD e Checklist)", value=EMPRESA_ATUAL["endereco_completo"], disabled=not master_liberado)

            et1, et2 = st.columns(2)
            cfg_tels = et1.text_input(
                "Telefones / WhatsApp — Matriz (Divino)",
                value=EMPRESA_ATUAL["telefones"],
                disabled=not master_liberado,
            )
            cfg_tels_sul = et2.text_input(
                "Telefones / WhatsApp — Sul de Minas (Poços de Caldas / Varginha)",
                value=EMPRESA_ATUAL.get("telefones_sul_mg", "(35) 99911-4482 / (31) 99100-7610"),
                disabled=not master_liberado,
                help="Sai automaticamente em todos os PDFs das propostas emitidas pelas unidades de Poços de Caldas e Varginha.",
            )

            e6, e7 = st.columns([2.2, 0.8])
            cfg_cid = e6.text_input("Cidade Padrão", value=EMPRESA_ATUAL["cidade_padrao"], disabled=not master_liberado)
            cfg_uf = e7.text_input("UF Padrão", value=EMPRESA_ATUAL["uf_padrao"], max_chars=2, disabled=not master_liberado)

            st.markdown("**Códigos de Cooperativas / Agências nos Formulários Bancários:**")
            b1, b2, b3 = st.columns(3)
            cfg_sic_sing = b1.text_input("Sicoob — Singular", value=EMPRESA_ATUAL["sicoob_singular"], disabled=not master_liberado)
            cfg_sic_coop = b2.text_input("Sicoob — Nome Cooperativa", value=EMPRESA_ATUAL["sicoob_cooperativa"], disabled=not master_liberado)
            cfg_cresol = b3.text_input("Cresol — Nome Cooperativa", value=EMPRESA_ATUAL["cresol_cooperativa"], disabled=not master_liberado)

            b4, b5 = st.columns(2)
            cfg_cx_cod = b4.text_input("Caixa — Código Agência", value=EMPRESA_ATUAL["caixa_cod_agencia"], disabled=not master_liberado)
            cfg_cx_nome = b5.text_input("Caixa — Nome Agência Padrão", value=EMPRESA_ATUAL["caixa_nome_agencia"], disabled=not master_liberado)

            if st.form_submit_button("💾 Salvar Dados da Empresa", type="primary", disabled=not master_liberado, use_container_width=True):
                ok_emp_cnpj, msg_emp_cnpj, dig_emp_cnpj = validar_cpf_cnpj(cfg_cnpj, permitir_vazio=False, somente_cnpj=True)
                if not ok_emp_cnpj:
                    st.error(f"❌ {msg_emp_cnpj}")
                    st.stop()
                novo_emp = {
                    "nome_fantasia": cfg_nome_fant.strip(),
                    "razao_social": cfg_razao.strip(),
                    "cnpj": fmt_doc(cfg_cnpj.strip()) or cfg_cnpj.strip(),
                    "endereco_completo": cfg_end.strip(),
                    "telefones": cfg_tels.strip(),
                    "telefones_sul_mg": cfg_tels_sul.strip(),
                    "email": cfg_email.strip(),
                    "cidade_padrao": cfg_cid.strip(),
                    "uf_padrao": cfg_uf.strip().upper()[:2],
                    "sicoob_singular": cfg_sic_sing.strip(),
                    "sicoob_cooperativa": cfg_sic_coop.strip(),
                    "cresol_cooperativa": cfg_cresol.strip(),
                    "caixa_cod_agencia": cfg_cx_cod.strip(),
                    "caixa_nome_agencia": cfg_cx_nome.strip(),
                }
                salvar_configuracao_sistema("empresa", novo_emp, "EDITAR_EMPRESA", f"Razão Social: {novo_emp['razao_social']} | CNPJ: {novo_emp['cnpj']}")
                st.session_state["_msg_cfg_master"] = ("ok", "✅ Dados da Empresa atualizados com sucesso! Todos os PDFs já refletem os novos dados.")
                st.rerun()

    # ========================================================================
    # SUB-ABA 7.2: HONORÁRIOS & PARÂMETROS GERAIS DO SISTEMA
    # ========================================================================
    with sub_par:
        st.markdown("#### 💰 Taxas da Ordem de Serviço & Comportamento do Sistema")
        with st.form("form_cfg_parametros_master"):
            p1, p2, p3 = st.columns(3)
            taxa_cheia_pct = p1.number_input(
                "Taxa Cheia de Honorários (%)",
                min_value=0.10,
                max_value=20.00,
                step=0.10,
                value=round(float(TAXA_CHEIA_ATUAL) * 100.0, 2),
                format="%.2f",
                disabled=not master_liberado,
            )
            min_online = p2.number_input(
                "Tempo p/ indicar 'Online agora' (min)",
                min_value=1,
                max_value=120,
                step=1,
                value=int(SISTEMA_ATUAL.get("minutos_online", 10)),
                disabled=not master_liberado,
            )
            auto_save_def = p3.checkbox(
                "Salvamento automático ligado por padrão",
                value=bool(SISTEMA_ATUAL.get("auto_save_padrao", True)),
                disabled=not master_liberado,
            )
            restringir_unid_cfg = st.checkbox(
                "🏢 Isolamento de Unidades: somente Admins e Supervisores têm acesso aos dados das demais unidades do escritório",
                value=bool(SISTEMA_ATUAL.get("restringir_dados_por_unidade", True)),
                disabled=not master_liberado,
                help="Ativado por padrão: atendentes e demais perfis visualizam e editam apenas os clientes, propostas, histórico e recibos da sua própria unidade/sede. Admins e Supervisores acessam todas as unidades.",
            )

            st.divider()
            st.markdown("**Faixas de Honorários da Ordem de Serviço (Taxas Finais em %):**")
            faixas_editadas = {}
            cols_f = st.columns(3)
            chaves_f_ord = sorted(FAIXAS_HONORARIOS_ATUAL.keys())
            for idx_f, kf in enumerate(chaves_f_ord):
                info_f = FAIXAS_HONORARIOS_ATUAL[kf]
                with cols_f[idx_f % 3]:
                    rot_atual = info_f.get("rotulo", f"Faixa {kf}")
                    pct_f = st.number_input(
                        f"Faixa #{kf} — Taxa final (%)",
                        min_value=0.0,
                        max_value=20.0,
                        step=0.05,
                        value=round(float(info_f.get("percentual", 0.0)) * 100.0, 2),
                        format="%.2f",
                        key=f"cfg_faixa_pct_{kf}",
                        disabled=not master_liberado,
                    )
                    faixas_editadas[kf] = pct_f

            st.divider()
            st.markdown("**📢 Aviso Geral & 🛠️ Modo Manutenção:**")
            aviso_eq = st.text_input(
                "Banner de aviso no topo para toda a equipe (deixe em branco para ocultar)",
                value=str(SISTEMA_ATUAL.get("aviso_equipe") or ""),
                disabled=not master_liberado,
            )
            modo_manut = st.checkbox(
                "🛠️ Ativar MODO MANUTENÇÃO (bloqueia acesso de todos os usuários, exceto ADMIN MASTER)",
                value=bool(SISTEMA_ATUAL.get("modo_manutencao", False)),
                disabled=not master_liberado,
            )
            msg_manut = st.text_area(
                "Mensagem exibida à equipe quando o Modo Manutenção estiver ligado",
                value=str(SISTEMA_ATUAL.get("mensagem_manutencao") or CONFIG_SISTEMA_PADRAO["mensagem_manutencao"]),
                height=70,
                disabled=not master_liberado,
            )

            if st.form_submit_button("💾 Salvar Honorários e Parâmetros do Sistema", type="primary", disabled=not master_liberado, use_container_width=True):
                nova_taxa_cheia = round(float(taxa_cheia_pct) / 100.0, 6)
                novo_sis = {
                    "taxa_honorario_cheia": nova_taxa_cheia,
                    "auto_save_padrao": bool(auto_save_def),
                    "modo_manutencao": bool(modo_manut),
                    "mensagem_manutencao": msg_manut.strip() or CONFIG_SISTEMA_PADRAO["mensagem_manutencao"],
                    "aviso_equipe": aviso_eq.strip(),
                    "minutos_online": int(min_online),
                    "restringir_dados_por_unidade": bool(restringir_unid_cfg),
                }
                novas_faixas_json = {}
                for kf, pct_val in faixas_editadas.items():
                    pct_dec = round(float(pct_val) / 100.0, 6)
                    desc_dec = max(0.0, round(nova_taxa_cheia - pct_dec, 6))
                    pct_br = f"{pct_val:.2f}%".replace(".", ",")
                    desc_br = f"{desc_dec * 100:.2f}%".replace(".", ",")
                    if pct_dec == 0:
                        rotulo_novo = f"Isento — Desconto de {desc_br} (Taxa final 0,00%)"
                    elif desc_dec <= 1e-6:
                        rotulo_novo = f"Sem desconto — {pct_br} (Valor Cheio)"
                    else:
                        rotulo_novo = f"Desconto de {desc_br} — Taxa final {pct_br}"
                    novas_faixas_json[str(kf)] = {
                        "rotulo": rotulo_novo,
                        "percentual": pct_dec,
                        "desconto_pct": desc_dec,
                    }

                salvar_configuracao_sistema(
                    "sistema",
                    novo_sis,
                    "EDITAR_PARAMETROS_SISTEMA",
                    f"Taxa cheia: {taxa_cheia_pct:.2f}% | Manutenção: {modo_manut} | Auto-save: {auto_save_def} | Isolamento unidades: {restringir_unid_cfg}",
                )
                salvar_configuracao_sistema(
                    "faixas_honorarios",
                    novas_faixas_json,
                    "EDITAR_FAIXAS_HONORARIOS",
                    f"{len(novas_faixas_json)} faixas atualizadas",
                )
                st.session_state["_msg_cfg_master"] = ("ok", "✅ Parâmetros do sistema e faixas de honorários salvos com sucesso!")
                st.rerun()

    # ========================================================================
    # SUB-ABA 7.3: LISTAS AUXILIARES & CATÁLOGO DE LINHAS DE CRÉDITO
    # ========================================================================
    with sub_lst:
        st.markdown("#### 📚 Gerenciar Listas Selecionáveis (Bancos, Culturas, Carências, etc.)")
        cat_map = {
            "BANCO": "Bancos / Cooperativas de Destino",
            "CULTURA": "Culturas / Atividades de Minas Gerais",
            "CARENCIA": "Opções de Carência",
            "TIPO_CLIENTE": "Tipos de Cliente / Enquadramento",
            "TIPO_ENVIO": "Tipos de Envio dos Documentos",
            "GARANTIA_REAL": "Tipos de Garantia Real",
        }
        cat_sel = st.selectbox(
            "Escolha a lista para editar:",
            options=list(cat_map.keys()),
            format_func=lambda k: cat_map[k],
            key="cfg_master_cat_sel",
        )
        itens_atuais_cat = listas_cat.get(cat_sel, [])
        st.caption(f"Itens ativos em **{cat_map[cat_sel]}** ({len(itens_atuais_cat)}): " + ", ".join(itens_atuais_cat))

        cl1, cl2 = st.columns(2)
        with cl1:
            with st.form(f"form_add_lista_{cat_sel}", clear_on_submit=True):
                novo_item_lst = st.text_input("Novo item para adicionar à lista", disabled=not master_liberado)
                if st.form_submit_button("➕ Adicionar Item", disabled=not master_liberado, use_container_width=True):
                    txt_novo = normalizar_espacos(novo_item_lst)
                    if txt_novo:
                        lc = dict(cfg_sys.get("listas_custom") or {"adicoes": {}, "remocoes": {}})
                        ad = dict(lc.get("adicoes") or {})
                        rm = dict(lc.get("remocoes") or {})
                        lista_ad = list(ad.get(cat_sel) or [])
                        if txt_novo.upper() not in {x.upper() for x in lista_ad}:
                            lista_ad.append(txt_novo)
                        ad[cat_sel] = lista_ad
                        rm[cat_sel] = [x for x in (rm.get(cat_sel) or []) if x.upper() != txt_novo.upper()]
                        salvar_configuracao_sistema("listas_custom", {"adicoes": ad, "remocoes": rm}, "ADICIONAR_ITEM_LISTA", f"{cat_sel}: +{txt_novo}")
                        st.session_state["_msg_cfg_master"] = ("ok", f"✅ '{txt_novo}' adicionado em {cat_map[cat_sel]}!")
                        st.rerun()
                    else:
                        st.warning("Digite o nome do item antes de adicionar.")

        with cl2:
            with st.form(f"form_rem_lista_{cat_sel}"):
                item_rem = st.selectbox("Selecionar item para ocultar da lista", [""] + itens_atuais_cat, disabled=not master_liberado)
                if st.form_submit_button("🗑️ Remover / Ocultar Item", disabled=not master_liberado, use_container_width=True):
                    if item_rem:
                        lc = dict(cfg_sys.get("listas_custom") or {"adicoes": {}, "remocoes": {}})
                        ad = dict(lc.get("adicoes") or {})
                        rm = dict(lc.get("remocoes") or {})
                        ad[cat_sel] = [x for x in (ad.get(cat_sel) or []) if x.upper() != item_rem.upper()]
                        lista_rm = list(rm.get(cat_sel) or [])
                        if item_rem.upper() not in {x.upper() for x in lista_rm}:
                            lista_rm.append(item_rem)
                        rm[cat_sel] = lista_rm
                        salvar_configuracao_sistema("listas_custom", {"adicoes": ad, "remocoes": rm}, "REMOVER_ITEM_LISTA", f"{cat_sel}: -{item_rem}")
                        st.session_state["_msg_cfg_master"] = ("ok", f"✅ '{item_rem}' removido de {cat_map[cat_sel]}.")
                        st.rerun()
                    else:
                        st.warning("Selecione um item para remover.")

        st.divider()
        st.markdown("#### 🌾 Catálogo de Linhas de Crédito, Descrições da OS e Itens Financiáveis")
        servs_ord_cfg = ordenar_alfabetico_ptbr(list(catalogo_servicos.keys()))
        serv_sel_cfg = st.selectbox(
            "Selecione um serviço existente para editar (ou escolha '➕ CADASTRAR NOVO SERVIÇO'):",
            options=["➕ CADASTRAR NOVO SERVIÇO"] + servs_ord_cfg,
            key="cfg_master_serv_sel",
        )
        eh_novo_serv = (serv_sel_cfg == "➕ CADASTRAR NOVO SERVIÇO")
        info_s_atual = {} if eh_novo_serv else catalogo_servicos.get(serv_sel_cfg, {})

        with st.form("form_cfg_servico_master"):
            cs1, cs2 = st.columns([2, 1.2])
            nome_serv_in = cs1.text_input(
                "Nome do Serviço (Linha + Serviço) *",
                value="" if eh_novo_serv else serv_sel_cfg,
                disabled=(not master_liberado) or (not eh_novo_serv),
                placeholder="Ex.: PRONAF - FLORESTA",
            )
            grupo_atual_s = str(info_s_atual.get("linha") or GRUPOS_LINHAS_CREDITO_PADRAO[0])
            op_grupos_a7 = list(GRUPOS_LINHAS_CREDITO_PADRAO)
            if grupo_atual_s and grupo_atual_s not in op_grupos_a7:
                op_grupos_a7.append(grupo_atual_s)
            idx_g_a7 = op_grupos_a7.index(grupo_atual_s) if grupo_atual_s in op_grupos_a7 else 0
            linha_serv_in = cs2.selectbox(
                "Grupo / Linha de Crédito *",
                options=op_grupos_a7,
                index=idx_g_a7,
                disabled=not master_liberado,
            )
            desc_serv_in = st.text_area(
                "Descrição Técnica (preenche a Ordem de Serviço automaticamente)",
                value="" if eh_novo_serv else str(info_s_atual.get("descricao") or ""),
                height=90,
                disabled=not master_liberado,
            )
            itens_serv_in = st.text_area(
                "Itens Financiáveis desta Linha (digite 1 item por linha)",
                value="" if eh_novo_serv else "\n".join(info_s_atual.get("itens") or []),
                height=130,
                disabled=not master_liberado,
            )
            if st.form_submit_button("💾 Salvar Linha / Serviço no Sistema", type="primary", disabled=not master_liberado, use_container_width=True):
                nome_s_limpo = normalizar_espacos(nome_serv_in).upper()
                linha_s_limpa = normalizar_grupo_linha_credito(linha_serv_in, nome_s_limpo)
                itens_limpos = ordenar_alfabetico_ptbr([normalizar_espacos(x).upper() for x in itens_serv_in.splitlines() if x.strip()])
                if not nome_s_limpo or not linha_s_limpa:
                    st.error("❌ Preencha o Nome do Serviço e o Grupo / Linha de Crédito.")
                else:
                    sc = dict(cfg_sys.get("servicos_custom") or {})
                    sc[nome_s_limpo] = {
                        "linha": linha_s_limpa,
                        "descricao": desc_serv_in.strip(),
                        "itens": itens_limpos,
                    }
                    salvar_configuracao_sistema("servicos_custom", sc, "EDITAR_SERVICO_CREDITO", f"{nome_s_limpo} ({len(itens_limpos)} itens)")
                    st.session_state["_msg_cfg_master"] = ("ok", f"✅ Serviço '{nome_s_limpo}' salvo com sucesso!")
                    st.rerun()

    # ========================================================================
    # SUB-ABA 7.4: COFRE DE SENHAS DOS USUÁRIOS (100% EXCLUSIVO ADMIN MASTER)
    # ========================================================================
    with sub_cofre:
        st.markdown("#### 🔐 Cofre de Senhas dos Usuários (Exclusivo Admin Master)")
        st.caption(
            "Sempre que uma senha for criada, alterada pelo próprio usuário ou redefinida na Aba 6, "
            "ela é armazenada de forma criptografada neste cofre exclusivo do Admin Master (`regularizesulmg@gmail.com`)."
        )

        if not master_liberado:
            st.warning(
                "🔒 **Cofre Bloqueado:** Digite a **Senha do Administrador Master** no topo desta Aba 7 e clique em "
                "**👑 Desbloquear Sistema** para consultar as senhas atuais e o histórico de alterações."
            )
        else:
            revelar_senhas = st.toggle(
                "👁️ Revelar senhas na tela",
                value=False,
                key="master_revelar_senhas_cofre",
                help="Por segurança, as senhas ficam ocultas como •••••••• até você ativar esta chave.",
            )

            # 1. Senha atual de cada usuário
            try:
                with engine.connect() as conn:
                    df_cofre_u = pd.read_sql(
                        text("""
                            SELECT email, nome, perfil, ativo, senha_cofre, senha_alterada_em, senha_alterada_por
                            FROM usuarios_sistema
                            ORDER BY LOWER(email)
                        """),
                        conn,
                    )
                    df_hist_s = pd.read_sql(
                        text("""
                            SELECT id, usuario_email, usuario_nome, senha_cofre, alterado_por, origem, alterado_em
                            FROM historico_senhas_cofre
                            ORDER BY id DESC
                            LIMIT 200
                        """),
                        conn,
                    )

                qtd_legado_rec = 0
                qtd_ilegivel = 0
                for tok_chk in list(df_cofre_u["senha_cofre"].dropna()) + list(df_hist_s["senha_cofre"].dropna()):
                    tok_s = str(tok_chk or "").strip()
                    if not tok_s:
                        continue
                    if not _token_cofre_usa_chave_atual(tok_s):
                        if descriptografar_senha_cofre_master(tok_s) is not None:
                            qtd_legado_rec += 1
                        else:
                            qtd_ilegivel += 1

                if qtd_legado_rec > 0:
                    st.info(
                        f"🔄 **{qtd_legado_rec} registro(s) do cofre foram recuperados automaticamente** a partir de um formato anterior da `DATABASE_URL` "
                        "(ex.: troca de porta `6543` → `5432` ou `?sslmode=require`). Clique abaixo para atualizar definitivamente no banco com a chave atual:"
                    )
                    if st.button("🔄 Atualizar Cofre para a Chave Atual (1 clique)", type="primary", key="btn_migrar_cofre_v51"):
                        qu, qh, qg = recriptografar_cofre_banco()
                        registrar_auditoria("MIGRAR_COFRE_SENHAS", f"Re-criptografados: {qu} usuário(s), {qh} histórico(s), {qg} chave(s) API")
                        st.session_state["_msg_cfg_master"] = (
                            "ok",
                            f"✅ Cofre atualizado com sucesso! ({qu} senha(s) atual(is), {qh} registro(s) de histórico e {qg} chave(s) API re-criptografados).",
                        )
                        st.rerun()

                if not df_cofre_u.empty:
                    # Consulta rápida com botão de copiar (1 clique)
                    emails_cofre = ordenar_alfabetico_ptbr(df_cofre_u["email"].tolist())
                    sel_u_cofre = st.selectbox(
                        "🔎 Consultar / copiar senha de um usuário específico:",
                        options=emails_cofre,
                        key="master_cofre_sel_u",
                    )
                    row_sel = df_cofre_u[df_cofre_u["email"].str.lower() == sel_u_cofre.lower()].iloc[0]
                    senha_dec_sel = descriptografar_senha_cofre_master(row_sel.get("senha_cofre"))
                    if senha_dec_sel:
                        if revelar_senhas:
                            st.markdown(f"**Senha atual de `{sel_u_cofre}` (clique no ícone à direita para copiar):**")
                            st.code(senha_dec_sel, language="text")
                        else:
                            st.info(f"🔐 Senha registrada no cofre para `{sel_u_cofre}`. Ative **👁️ Revelar senhas na tela** acima para visualizar ou copiar.")
                    else:
                        st.caption(
                            f"ℹ️ A senha de `{sel_u_cofre}` ainda não pôde ser exibida (usuário antigo ou gravado com outra chave de banco). "
                            "Ela aparecerá aqui automaticamente assim que o usuário fizer login, alterar a senha ou você usar a recuperação abaixo."
                        )

                    st.divider()
                    st.markdown("##### 👥 Senha Atual de Todos os Usuários")
                    linhas_cofre = []
                    for _, rc in df_cofre_u.iterrows():
                        s_dec = descriptografar_senha_cofre_master(rc.get("senha_cofre"))
                        if s_dec:
                            senha_exib = s_dec if revelar_senhas else "••••••••"
                        else:
                            senha_exib = "Disponível no próximo login ou alteração"

                        dt_alt = rc.get("senha_alterada_em")
                        if pd.notna(dt_alt):
                            dt_v = pd.to_datetime(dt_alt)
                            if dt_v.tzinfo is None:
                                dt_v = dt_v.tz_localize("UTC")
                            dt_alt_txt = dt_v.astimezone(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M")
                        else:
                            dt_alt_txt = ""

                        linhas_cofre.append({
                            "Nome": rc["nome"] or "",
                            "E-mail": rc["email"],
                            "Perfil": "👑 ADMIN MASTER" if eh_admin_master(rc["email"]) else rc["perfil"],
                            "Status": "✅ Ativo" if (eh_admin_master(rc["email"]) or rc["ativo"]) else "⛔ Desativado",
                            "Senha Atual": senha_exib,
                            "Alterada em (Brasília)": dt_alt_txt,
                            "Alterada por": rc.get("senha_alterada_por") or "",
                        })
                    st.dataframe(pd.DataFrame(linhas_cofre), use_container_width=True, hide_index=True)

                st.divider()
                st.markdown("##### 🕒 Histórico de Alterações de Senha")
                if not df_hist_s.empty:
                    linhas_hs = []
                    for _, rh in df_hist_s.iterrows():
                        s_h_dec = descriptografar_senha_cofre_master(rh.get("senha_cofre"))
                        if s_h_dec:
                            senha_h_exib = s_h_dec if revelar_senhas else "••••••••"
                        else:
                            senha_h_exib = "(indisponível)"

                        dt_h = pd.to_datetime(rh["alterado_em"])
                        if dt_h.tzinfo is None:
                            dt_h = dt_h.tz_localize("UTC")
                        dt_h_txt = dt_h.astimezone(FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M:%S")

                        linhas_hs.append({
                            "Data / Hora (Brasília)": dt_h_txt,
                            "Usuário": rh["usuario_email"],
                            "Nome": rh.get("usuario_nome") or "",
                            "Nova Senha": senha_h_exib,
                            "Alterada por": rh["alterado_por"],
                            "Origem": rh.get("origem") or "",
                        })
                    st.dataframe(pd.DataFrame(linhas_hs), use_container_width=True, hide_index=True)
                else:
                    st.info("Ainda não há alterações de senha registradas no histórico. Toda nova criação ou troca de senha aparecerá aqui automaticamente.")

                if qtd_ilegivel > 0:
                    st.divider()
                    with st.expander(f"🛠️ Recuperar {qtd_ilegivel} registro(s) criptografado(s) com DATABASE_URL / senha de banco antiga", expanded=True):
                        st.caption(
                            "Se você trocou a senha do banco no Supabase ou usava outra `DATABASE_URL` quando essas senhas foram salvas, "
                            "cole a `DATABASE_URL` antiga abaixo uma única vez para descriptografar e migrar tudo para a chave atual."
                        )
                        with st.form("form_recuperar_cofre_antigo", clear_on_submit=True):
                            url_ant_in = st.text_input(
                                "DATABASE_URL antiga (ou CHAVE_COFRE_SENHAS antiga):",
                                type="password",
                                placeholder="postgresql://postgres....",
                            )
                            if st.form_submit_button("🔓 Recuperar e Migrar Cofre Agora", type="primary"):
                                if not url_ant_in.strip():
                                    st.error("Cole a DATABASE_URL antiga acima.")
                                else:
                                    qu, qh, qg = recriptografar_cofre_banco(segredos_extras=[url_ant_in.strip()])
                                    if (qu + qh + qg) > 0:
                                        registrar_auditoria("RECUPERAR_COFRE_ANTIGO", f"Migrados: {qu} usuário(s), {qh} histórico(s), {qg} API key")
                                        st.session_state["_msg_cfg_master"] = (
                                            "ok",
                                            f"✅ Recuperação concluída! {qu} senha(s) atual(is) e {qh} histórico(s) foram recuperados e migrados.",
                                        )
                                        st.rerun()
                                    else:
                                        st.warning("Nenhum registro pôde ser aberto com essa string. Confira se é exatamente a DATABASE_URL usada na época.")
            except Exception as exc_cofre:
                st.warning(f"Erro ao carregar o cofre de senhas: {exc_cofre}")

    # ========================================================================
    # SUB-ABA 7.5: CONTROLE DE ADMINS MASTER, SAÚDE DO BANCO E RESTAURAÇÃO
    # ========================================================================
    with sub_seg:
        st.markdown("#### 👑 Hierarquia de Segurança — Admin Master vs Admin Operacional")
        admins_m_lista = sorted(obter_admins_master())
        st.success("**Conta ADMIN MASTER ativa (única com acesso a esta Aba 7):**\n\n" + "\n".join(f"- 👑 `{e}`" for e in admins_m_lista))
        st.caption(
            "Para acrescentar ou remover um e-mail de Admin Master, edite `ADMIN_MASTER_EMAILS` no arquivo `config.py` "
            "(ou adicione `ADMIN_MASTER_EMAILS = [\"email@dominio.com\"]` nos Secrets do Streamlit). "
            "Para definir uma senha mestra separada, adicione `SENHA_ADMIN_MASTER = \"SuaSenha\"` nos Secrets."
        )

        st.divider()
        st.markdown("#### 🗄️ Resumo do Banco de Dados PostgreSQL (Supabase)")
        try:
            with engine.connect() as conn:
                tot_cli = conn.execute(text("SELECT COUNT(*) FROM clientes")).scalar() or 0
                tot_prop_r = conn.execute(text("SELECT COUNT(*) FROM propriedades")).scalar() or 0
                tot_propostas = conn.execute(text("SELECT COUNT(*) FROM propostas")).scalar() or 0
                tot_contab = conn.execute(text("SELECT COUNT(*) FROM contabilidades")).scalar() or 0
                tot_usrs = conn.execute(text("SELECT COUNT(*) FROM usuarios_sistema")).scalar() or 0
                tot_docs_db = conn.execute(text("SELECT COUNT(*) FROM proposta_documentos")).scalar() or 0
                tot_aud = conn.execute(text("SELECT COUNT(*) FROM auditoria_sistema")).scalar() or 0
            b1, b2, b3, b4, b5, b6, b7 = st.columns(7)
            b1.metric("Clientes", tot_cli)
            b2.metric("Propriedades", tot_prop_r)
            b3.metric("Propostas", tot_propostas)
            b4.metric("Docs Anexos", tot_docs_db)
            b5.metric("Contabilidades", tot_contab)
            b6.metric("Usuários", tot_usrs)
            b7.metric("Auditoria", tot_aud)
        except Exception as exc_db:
            st.warning(f"Não foi possível consultar as estatísticas do banco: {exc_db}")

        st.divider()
        st.markdown("#### 🤖 Chave da API Gemini (Análise Inteligente de PDFs e Fotos)")
        tem_key_sec = bool(str(st.secrets.get("GEMINI_API_KEY") or "").strip())
        tok_key_db = str((SISTEMA_ATUAL or {}).get("gemini_api_key_cofre") or "").strip()
        key_db_dec = descriptografar_senha_cofre(tok_key_db) if tok_key_db else None
        tem_key_db_valida = bool(key_db_dec)
        if tem_key_sec:
            st.success("✅ **API Gemini ativa via Streamlit Secrets (`GEMINI_API_KEY`).** A equipe já pode usar a análise por IA na Aba 1.")
        elif tem_key_db_valida:
            st.success("✅ **API Gemini ativa (chave salva criptografada no banco pelo Admin Master).** A equipe já pode usar a análise por IA na Aba 1.")
        elif tok_key_db:
            st.warning(
                "⚠️ Existe uma chave Gemini salva anteriormente no banco, mas ela não pôde ser descriptografada com a chave atual. "
                "Cole sua chave do Google AI Studio abaixo e clique em **💾 Salvar Chave Criptografada** para reativar."
            )
        else:
            st.info(
                "ℹ️ A verificação por regras oficiais MCR 2026/2027 funciona sem chave. Para ativar a **leitura de PDFs e fotos com IA Gemini**, "
                'crie uma chave gratuita no Google AI Studio (começa com `AIza...`) e cole abaixo — ou adicione `GEMINI_API_KEY = "AIza..."` nos Secrets do Streamlit.'
            )
        st.link_button("🔑 Abrir Google AI Studio para criar/copiar chave (aistudio.google.com/apikey)", "https://aistudio.google.com/apikey")
        with st.form("form_cfg_gemini_key_master", clear_on_submit=True):
            gk_in = st.text_input(
                "Chave da API Gemini (Google AI Studio — começa com AIza...)",
                type="password",
                disabled=not master_liberado,
                placeholder="Cole a chave da API Gemini aqui (começa com AIza...)",
            )
            cg1, cg2 = st.columns(2)
            btn_save_gk = cg1.form_submit_button("💾 Salvar Chave Criptografada", type="primary", disabled=not master_liberado, use_container_width=True)
            btn_rem_gk = cg2.form_submit_button("🗑️ Remover Chave Salva", disabled=(not master_liberado) or (not bool(tok_key_db)), use_container_width=True)
            if btn_save_gk:
                if len(gk_in.strip()) < 15:
                    st.error("❌ Informe uma chave de API Gemini válida.")
                else:
                    tok_gk = criptografar_senha_cofre(gk_in.strip())
                    salvar_configuracao_sistema("gemini_api_key_cofre", {"token": tok_gk}, "CONFIGURAR_GEMINI_API", "Chave da API Gemini salva criptografada")
                    st.session_state["_msg_cfg_master"] = ("ok", "✅ Chave da API Gemini salva com criptografia! Análise por IA ativada.")
                    st.rerun()
            if btn_rem_gk:
                salvar_configuracao_sistema("gemini_api_key_cofre", {"token": ""}, "REMOVER_GEMINI_API", "Chave da API Gemini removida")
                st.session_state["_msg_cfg_master"] = ("ok", "🗑️ Chave da API Gemini removida do banco.")
                st.rerun()

        st.divider()
        with st.expander("♻️ Restaurar Configurações Padrão de Fábrica (não apaga clientes nem propostas)"):
            st.warning("Esta ação limpa apenas as personalizações salvas na tabela `configuracoes_sistema`, voltando empresa, honorários e listas para o padrão do `config.py`. Seus clientes, propostas e usuários NÃO são afetados.")
            with st.form("form_reset_cfg_master", clear_on_submit=True):
                senha_reset = st.text_input("🔑 Confirme com a Senha do Admin Master *", type="password")
                if st.form_submit_button("♻️ Restaurar Padrão de Fábrica"):
                    if validar_senha_admin_master(senha_reset):
                        with engine.begin() as conn:
                            conn.execute(text("DELETE FROM configuracoes_sistema"))
                        carregar_configuracoes_sistema.clear()
                        carregar_listas_auxiliares.clear()
                        registrar_auditoria("RESTAURAR_PADRAO_SISTEMA", "Todas as configurações voltaram ao padrão do config.py")
                        st.session_state["_msg_cfg_master"] = ("ok", "♻️ Configurações do sistema restauradas para o padrão original!")
                        st.rerun()
                    else:
                        st.error("❌ Senha do Admin Master incorreta.")

    # ========================================================================
    # SUB-ABA 7.5: LOG DE AUDITORIA DO SISTEMA (EXCLUSIVO ADMIN MASTER)
    # ========================================================================
    with sub_aud:
        st.markdown("#### 📜 Log de Auditoria (Alterações de Configurações e Usuários)")
        try:
            with engine.connect() as conn:
                df_aud = pd.read_sql(
                    text("""
                        SELECT id, data_hora, usuario_email, acao, detalhes
                        FROM auditoria_sistema
                        ORDER BY id DESC
                        LIMIT 300
                    """),
                    conn,
                )
            if not df_aud.empty:
                df_aud_show = df_aud.copy()
                dt_ser = pd.to_datetime(df_aud_show["data_hora"])
                if dt_ser.dt.tz is None:
                    dt_ser = dt_ser.dt.tz_localize("UTC")
                df_aud_show["data_hora"] = dt_ser.dt.tz_convert(FUSO_BRASILIA).dt.strftime("%d/%m/%Y %H:%M:%S")
                df_aud_show = df_aud_show.rename(columns={
                    "id": "ID",
                    "data_hora": "Data / Hora (Brasília)",
                    "usuario_email": "Usuário",
                    "acao": "Ação",
                    "detalhes": "Detalhes",
                })
                st.dataframe(df_aud_show, use_container_width=True, hide_index=True)

                buf_aud = io.BytesIO()
                with pd.ExcelWriter(buf_aud, engine="openpyxl") as writer:
                    df_aud_show.to_excel(writer, index=False, sheet_name="Auditoria_Sistema")
                st.download_button(
                    "📥 Exportar Auditoria em Excel (.xlsx)",
                    data=buf_aud.getvalue(),
                    file_name="auditoria_sistema_regularize.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            else:
                st.info("Ainda não há registros de auditoria salvos. As próximas alterações em configurações e usuários aparecerão aqui automaticamente.")
        except Exception as exc_aud:
            st.warning(f"Erro ao carregar auditoria: {exc_aud}")


# ============================================================================
# 9. ROLAGEM GARANTIDA AO TOPO DA TELA AO TROCAR DE PÁGINA
#    Roda somente após clicar para trocar de página, zerando a barra de rolagem
#    em todos os containers principais para a nova aba iniciar sempre no topo.
# ============================================================================
if st.session_state.pop("_rolar_para_topo", False):
    nonce_scroll = int(st.session_state.get("_scroll_nonce", 0))
    components.html(
        f"""
        <!-- regularize-scroll-top-{nonce_scroll} -->
        <script>
        (function() {{
            function voltarAoTopo() {{
                try {{
                    const win = window.parent;
                    const doc = win.document;

                    // 1. Zera scrollTop em todos os containers principais conhecidos do Streamlit
                    const seletores = [
                        'section[data-testid="stMain"]',
                        'div[data-testid="stAppViewContainer"]',
                        'div[data-testid="stMainBlockContainer"]',
                        'div[data-testid="stApp"]',
                        'section.main',
                        'main'
                    ];
                    seletores.forEach(function(sel) {{
                        doc.querySelectorAll(sel).forEach(function(el) {{
                            el.scrollTop = 0;
                            if (typeof el.scrollTo === "function") {{
                                el.scrollTo(0, 0);
                            }}
                        }});
                    }});

                    // 2. Varre qualquer outro elemento rolável fora da barra lateral
                    doc.querySelectorAll('section, div, main').forEach(function(el) {{
                        if (el.scrollTop > 0 && !el.closest('section[data-testid="stSidebar"]')) {{
                            el.scrollTop = 0;
                        }}
                    }});

                    if (doc.documentElement) doc.documentElement.scrollTop = 0;
                    if (doc.body) doc.body.scrollTop = 0;
                    win.scrollTo(0, 0);
                }} catch (e) {{}}
            }}

            voltarAoTopo();
            if (window.parent && window.parent.requestAnimationFrame) {{
                window.parent.requestAnimationFrame(voltarAoTopo);
            }}
            setTimeout(voltarAoTopo, 60);
            setTimeout(voltarAoTopo, 180);
            setTimeout(voltarAoTopo, 350);
            setTimeout(voltarAoTopo, 600);
        }})();
        </script>
        """,
        height=0,
    )
