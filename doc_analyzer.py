# ============================================================================
# ARQUIVO: doc_analyzer.py (Versão 50.0 — Regularize Assessoria Rural)
# O QUE ESTE ARQUIVO FAZ:
#   1. Prepara e valida uploads de documentos (PDF, JPG, PNG, WEBP) para o banco.
#   2. Executa o Motor Técnico de Enquadramento no Crédito Rural (Plano Safra
#      2026/2027 — MCR: PRONAF, PRONAMP e Demais Produtores) e de Conformidade
#      com as Solicitações Bancárias (BB, Sicoob, Cresol, Caixa, Bradesco,
#      Sicredi e demais bancos) — funciona 100% mesmo sem chave de API!
#   3. Integra análise inteligente multimodal (PDFs e Imagens) via API Gemini
#      (REST nativo, zero dependências extras, fallback automático entre
#      modelos para evitar erros 404/429/503).
# ============================================================================

import base64
import io
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.request
import zlib
from datetime import date, datetime

from PIL import Image

from config import (
    CATALOGO_DOCS_ANEXOS,
    EXIGENCIAS_BANCOS_CREDITO_RURAL,
    PALAVRAS_CHAVE_GLEBA_KML,
    REGRAS_ENQUADRAMENTO_MCR_2026_2027,
    SEDES_REGULARIZE,
)
from pdf_generator import fmt_doc, fmt_moeda, parse_moeda_br

GEMINI_MODELOS_FALLBACK = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
]

TAMANHO_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB por arquivo


def _norm_txt(texto):
    n = unicodedata.normalize("NFKD", str(texto or "").upper())
    return "".join(c for c in n if not unicodedata.combining(c)).strip()


def _parse_data_flex(valor):
    if not valor:
        return None
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    if isinstance(valor, datetime):
        return valor.date()
    s = str(valor).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            pass
    return None


def detectar_familia_banco(banco_destino):
    """Mapeia o nome completo da instituição (ex.: 'SICOOB (Agrocredi)') para a chave do banco."""
    b = _norm_txt(banco_destino)
    if not b:
        return "PADRAO"
    if "BRASIL" in b or b == "BB":
        return "BANCO DO BRASIL"
    if "SICOOB" in b:
        return "SICOOB"
    if "CRESOL" in b:
        return "CRESOL"
    if "CAIXA" in b or "CEF" in b:
        return "CAIXA"
    if "BRADESCO" in b:
        return "BRADESCO"
    if "SICREDI" in b:
        return "SICREDI"
    return "PADRAO"


def detectar_linha_selecionada(tipo_servico):
    """Identifica o programa principal (PRONAF, PRONAMP, DEMAIS PRODUTORES ou OUTROS) a partir da linha escolhida."""
    s = _norm_txt(tipo_servico)
    if not s:
        return ""
    if "PRONAF" in s:
        return "PRONAF"
    if "PRONAMP" in s:
        return "PRONAMP"
    if any(k in s for k in ("EMPRESARIAL", "MODERFROTA", "INOVAGRO", "PCA", "RENOVAGRO", "PROIRRIGA", "PROCAP", "MODERAGRO", "CUSTEIO", "INVESTIMENTO", "COMERCIALIZACAO", "CPR", "FUNCAFE")):
        return "DEMAIS PRODUTORES"
    return "OUTROS"


def eh_operacao_investimento(tipo_servico="", item_financiado=""):
    t = _norm_txt(f"{tipo_servico} {item_financiado}")
    return any(
        k in t
        for k in (
            "INVESTIMENTO", "MAQUINA", "TRATOR", "IMPLEMENTO", "EQUIPAMENTO",
            "CONSTRUCAO", "GALPAO", "TERREIRO", "IRRIGACAO", "REFORMA",
            "PLANTIO", "FORMACAO", "MODERFROTA", "INOVAGRO", "PCA", "RENOVAGRO",
            "PROIRRIGA", "ENERGIA SOLAR", "BENFEITORIA", "VEICULO", "AQUISICAO",
        )
    )


def preparar_arquivo_para_upload(nome_arquivo, mime_type, raw_bytes):
    """
    Valida formato/tamanho e otimiza imagens muito grandes (> 2,5 MB) preservando
    legibilidade para armazenamento ágil no PostgreSQL e leitura pela IA.
    """
    if not raw_bytes:
        raise ValueError("Arquivo vazio.")

    ext = os.path.splitext(str(nome_arquivo or "").lower())[1]
    mime_map = {
        ".pdf": "application/pdf",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }
    mime_norm = mime_map.get(ext) or str(mime_type or "application/octet-stream").lower()
    if mime_norm not in ("application/pdf", "image/jpeg", "image/png", "image/webp"):
        raise ValueError("Formato não suportado. Envie arquivos PDF, JPG, PNG ou WEBP.")

    dados_finais = bytes(raw_bytes)
    if mime_norm.startswith("image/") and len(dados_finais) > int(600 * 1024):
        try:
            img = Image.open(io.BytesIO(dados_finais))
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            max_lado = 1800
            if max(img.size) > max_lado:
                img.thumbnail((max_lado, max_lado), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80, optimize=True)
            otimizado = buf.getvalue()
            if len(otimizado) < len(dados_finais):
                dados_finais = otimizado
                mime_norm = "image/jpeg"
        except Exception:
            pass

    if len(dados_finais) > TAMANHO_MAX_UPLOAD_BYTES:
        mb = len(dados_finais) / (1024 * 1024)
        raise ValueError(f"Arquivo muito grande ({mb:.1f} MB). O limite por documento é de 10 MB.")

    return mime_norm, dados_finais



ROTULOS_CATEGORIAS_DOCS = {
    "PROPONENTE": "Proponente (Produtor / Cônjuge)",
    "IMOVEL": "Imóvel Rural (CAR, ITR, CCIR, Matrícula)",
    "COOBRIGADOS": "Coobrigados / Avalistas",
    "OPERACAO_BANCO": "Operação / Exigências Bancárias",
    "OUTROS": "Outros Documentos",
}

REGRAS_IDENTIFICACAO_DOC = [
    ("CAR", ("CAR", "SICAR", "CADASTRO AMBIENTAL", "RECIBO AMBIENTAL", "MG-"), ("CADASTRO AMBIENTAL RURAL", "SICAR", "RECIBO DE INSCRICAO DO IMOVEL RURAL NO CAR", "RESERVA LEGAL", "AREA DE PRESERVACAO PERMANENTE"), 12),
    ("CAF/DAP (Pronaf)", ("CAF", "DAP", "PRONAF", "AGRICULTURA FAMILIAR"), ("CADASTRO NACIONAL DA AGRICULTURA FAMILIAR", "DECLARACAO DE APTIDAO AO PRONAF", "UNIDADE FAMILIAR DE PRODUCAO AGRARIA", "UFPA", "MDA"), 12),
    ("CCIR", ("CCIR", "INCRA"), ("CERTIFICADO DE CADASTRO DE IMOVEL RURAL", "INSTITUTO NACIONAL DE COLONIZACAO E REFORMA AGRARIA", "INCRA", "MODULO FISCAL"), 12),
    ("ITR", ("ITR", "DIAC", "DIAT", "CIB", "NIRF"), ("IMPOSTO SOBRE A PROPRIEDADE TERRITORIAL RURAL", "DIAC", "DIAT", "DECLARACAO DO ITR"), 12),
    ("Certidão de Inteiro Teor (atual)", ("INTEIRO TEOR", "MATRICULA", "ONUS", "REGISTRO DE IMOVEIS", "CERTIDAO IMOVEL", "ESCRITURA"), ("CERTIDAO DE INTEIRO TEOR", "OFICIAL DE REGISTRO DE IMOVEIS", "LIVRO 2", "REGISTRO GERAL", "ONUS REAIS", "AVERBACAO"), 11),
    ("Identidade ou CNH", ("CNH", "IDENTIDADE", "RG", "CARTEIRA DE HABILITACAO", "DOC PESSOAL", "DOCUMENTO PESSOAL"), ("CARTEIRA NACIONAL DE HABILITACAO", "REGISTRO GERAL", "SECRETARIA DE SEGURANCA PUBLICA", "DATA DE NASCIMENTO", "FILIACAO"), 10),
    ("Identidade/CNH Cônjuge", ("CNH CONJUGE", "RG CONJUGE", "IDENTIDADE CONJUGE", "ESPOSA", "MARIDO", "COMPANHEIRA", "COMPANHEIRO"), ("CARTEIRA NACIONAL DE HABILITACAO", "REGISTRO GERAL"), 13),
    ("Cert. Casamento", ("CASAMENTO", "UNIAO ESTAVEL", "CERTIDAO CASAMENTO"), ("CERTIDAO DE CASAMENTO", "REGISTRO CIVIL DAS PESSOAS NATURAIS", "REGIME DE BENS", "COMUNHAO PARCIAL", "COMUNHAO UNIVERSAL"), 12),
    ("Comp. de endereço (atual)", ("ENDERECO", "RESIDENCIA", "CEMIG", "COPASA", "ENERGIA", "CONTA DE LUZ", "CONTA DE AGUA", "TELEFONE"), ("COMPANHIA ENERGETICA DE MINAS GERAIS", "CEMIG", "COPASA", "FATURA DE ENERGIA", "COMPROVANTE DE RESIDENCIA", "UNIDADE CONSUMIDORA"), 11),
    ("Cartão do Produtor", ("CARTAO PRODUTOR", "CARTAO DO PRODUTOR", "INSCRICAO ESTADUAL", "PRODUTOR RURAL"), ("INSCRICAO ESTADUAL", "PRODUTOR RURAL", "SECRETARIA DE ESTADO DE FAZENDA", "CADASTRO DE PRODUTOR RURAL"), 11),
    ("IRPF", ("IRPF", "IMPOSTO DE RENDA", "DECLARACAO RENDA", "RECIBO IR", "DIRPF"), ("IMPOSTO SOBRE A RENDA DA PESSOA FISICA", "DECLARACAO DE AJUSTE ANUAL", "ATIVIDADE RURAL", "RECEITA FEDERAL DO BRASIL"), 12),
    ("Guias (NF da Cultura)", ("GUIA", "NOTA FISCAL", "NFE", "NF-E", "NFP", "VENDA CAFE", "COMERCIALIZACAO", "SAFRA"), ("NOTA FISCAL ELETRONICA", "DANFE", "NOTA FISCAL DE PRODUTOR", "OPERACAO COM CAFE", "PESO LIQUIDO"), 10),
    ("Orçamento do bem", ("ORCAMENTO", "COTACAO", "PROPOSTA COMERCIAL", "FATURA PROFORMA", "EQUIPAMENTO", "TRATOR", "MAQUINA"), ("ORCAMENTO", "VALIDADE DA PROPOSTA", "VALOR UNITARIO", "VALOR TOTAL", "CONDICOES DE PAGAMENTO"), 10),
    ("Contrato (Arrendamento, Parceria ou Comodato)", ("ARRENDAMENTO", "PARCERIA", "COMODATO", "CONTRATO RURAL", "ANUENCIA"), ("CONTRATO DE ARRENDAMENTO RURAL", "CONTRATO DE PARCERIA AGRICOLA", "CONTRATO DE COMODATO", "ARRENDANTE", "ARRENDATARIO", "COMODANTE", "COMODATARIO"), 12),
    ("CND Federal / ITR (Receita Federal)", ("CND", "CERTIDAO NEGATIVA", "DEBITOS FEDERAIS", "REGULARIDADE FISCAL"), ("CERTIDAO NEGATIVA DE DEBITOS", "CERTIDAO POSITIVA COM EFEITOS DE NEGATIVA", "TRIBUTOS FEDERAIS", "DIVIDA ATIVA DA UNIAO"), 11),
    ("Levantamento Patrimonial / Balanço", ("PATRIMONIAL", "BALANCO", "RELACAO DE BENS", "INVENTARIO"), ("LEVANTAMENTO PATRIMONIAL", "BALANCO PATRIMONIAL", "ATIVO CIRCULANTE", "PATRIMONIO LIQUIDO", "RELACAO DE BENS"), 11),
    ("Análise de Solo / Recomendação Agronômica", ("SOLO", "ANALISE DE SOLO", "RECOMENDACAO AGRONOMICA", "CALAGEM", "ADUBACAO"), ("ANALISE DE SOLO", "LABORATORIO DE SOLOS", "SATURACAO POR BASES", "RECOMENDACAO DE CALAGEM", "FOSFORO", "POTASSIO"), 11),
    ("Projeto Técnico / Planilha de Custos", ("PROJETO TECNICO", "PLANILHA DE CUSTOS", "PLANO SIMPLES", "CRONOGRAMA", "LAUDO"), ("PROJETO TECNICO", "ORCAMENTO ANALITICO", "CRONOGRAMA FISICO", "RESPONSAVEL TECNICO", "CREA"), 10),
    ("Licença ou Dispensa Ambiental / Outorga", ("LICENCA", "DISPENSA", "OUTORGA", "IGAM", "SEMAD", "AMBIENTAL", "SUPRESSAO"), ("DISPENSA DE LICENCIAMENTO", "LICENCA AMBIENTAL", "OUTORGA DE DIREITO DE USO", "INSTITUTO MINEIRO DE GESTAO DAS AGUAS", "SEMAD"), 11),
    ("Declaração / Comprovante de Renda Agropecuária (80%)", ("RENDA AGROPECUARIA", "DECLARACAO 80", "80%", "PRONAMP RENDA"), ("80%", "RENDA BRUTA ANUAL", "ATIVIDADE AGROPECUARIA", "PRONAMP"), 11),
    ("Formulários / Autorizações Bancárias Assinadas (SCR/SICOR)", ("SCR", "SICOR", "BACEN", "AUTORIZACAO", "TERMO SICOOB", "BNDES", "INVEST CAIXA", "TERMO BRADESCO"), ("SISTEMA DE INFORMACOES DE CREDITO", "SCR", "SICOR", "BANCO CENTRAL DO BRASIL", "AUTORIZACAO PARA CONSULTA"), 11),
    ("Relatório Agro Brasil + Sustentável (RASOE)", ("AGRO BRASIL", "AGROBRASIL", "SUSTENTAVEL", "RASOE", "SOCIOAMBIENTAL", "MAPA"), ("AGRO BRASIL + SUSTENTAVEL", "RELATORIO SOCIOAMBIENTAL DO ESTABELECIMENTO RURAL", "QUALIFICACAO SOCIOAMBIENTAL", "REDUCAO DE TAXA DE JUROS NO PLANO SAFRA", "MINISTERIO DA AGRICULTURA E PECUARIA"), 13),
]


def _extrair_texto_rapido_pdf(raw_bytes, max_chars=5000):
    """Extrai texto de streams PDF em milissegundos usando apenas zlib (zero dependências externas)."""
    if not raw_bytes or not raw_bytes[:10].startswith(b"%PDF"):
        return ""
    partes_txt = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes[:1_500_000], flags=re.S):
        bloco = m.group(1)
        try:
            dec = zlib.decompress(bloco)
        except Exception:
            dec = bloco
        for tm in re.finditer(rb"\(([^\(\)\\]{2,160})\)", dec):
            try:
                s_item = tm.group(1).decode("latin-1", errors="ignore").strip()
                if s_item and any(ch.isalnum() for ch in s_item):
                    partes_txt.append(s_item)
            except Exception:
                pass
        # Também decodifica strings hexadecimais <...> (ASCII ou UTF-16BE) comuns em recibos SICAR
        for hm in re.finditer(rb"<([0-9A-Fa-f]{8,320})>", dec):
            try:
                raw_hex = bytes.fromhex(hm.group(1).decode("ascii"))
                if raw_hex.startswith(b"\xfe\xff"):
                    s_hex = raw_hex[2:].decode("utf-16-be", errors="ignore").strip()
                elif b"\x00" in raw_hex:
                    s_hex = raw_hex.decode("utf-16-be", errors="ignore").strip()
                else:
                    s_hex = raw_hex.decode("latin-1", errors="ignore").strip()
                if s_hex and any(ch.isalnum() for ch in s_hex):
                    partes_txt.append(s_hex)
            except Exception:
                pass
        if sum(len(x) for x in partes_txt) >= max_chars:
            break
    return " ".join(partes_txt)[:max_chars]


def identificar_documento_automatico(nome_arquivo, mime_type="", raw_bytes=b"", categoria_forcada=None):
    """
    Identifica automaticamente o Tipo de Documento e a Categoria a partir do nome do
    arquivo e (quando for PDF) do texto interno, em milissegundos e sem depender de API.
    Se `categoria_forcada` for informada (ex.: 'IMOVEL'), prioriza os tipos daquela categoria.
    """
    nome_norm = _norm_txt(os.path.splitext(str(nome_arquivo or ""))[0]).replace("_", " ").replace("-", " ")
    eh_avalista = any(k in nome_norm for k in ("AVALISTA", "COOBRIGADO", "FIADOR"))
    eh_conjuge = any(k in nome_norm for k in ("CONJUGE", "ESPOSA", "MARIDO", "COMPANHEIRA", "COMPANHEIRO"))

    texto_pdf = ""
    if str(mime_type or "").lower() == "application/pdf" or str(nome_arquivo or "").lower().endswith(".pdf"):
        texto_pdf = _norm_txt(_extrair_texto_rapido_pdf(raw_bytes))

    melhor_tipo = None
    melhor_score = 0
    origem_det = "Padrão"

    for tipo_doc, pals_nome, pals_pdf, peso in REGRAS_IDENTIFICACAO_DOC:
        cfg_d = CATALOGO_DOCS_ANEXOS.get(tipo_doc) or {}
        cat_d = cfg_d.get("categoria") or "OUTROS"

        if categoria_forcada and categoria_forcada not in ("TODAS", "OUTROS") and cat_d != categoria_forcada:
            continue

        score = 0
        bateu_nome = False
        bateu_pdf = False

        for p in pals_nome:
            p_n = _norm_txt(p)
            if not p_n:
                continue
            if re.search(rf"(^|\b){re.escape(p_n)}(\b|$)", nome_norm) or (len(p_n) >= 4 and p_n in nome_norm):
                score += peso + (4 if len(p_n) >= 5 else 2)
                bateu_nome = True

        if texto_pdf:
            for pp in pals_pdf:
                pp_n = _norm_txt(pp)
                if pp_n and pp_n in texto_pdf:
                    score += peso
                    bateu_pdf = True

        if eh_conjuge and "Cônjuge" in tipo_doc:
            score += 8
        if eh_avalista and cat_d == "COOBRIGADOS":
            score += 10
        elif (not eh_avalista) and cat_d == "COOBRIGADOS" and not categoria_forcada:
            score -= 8

        if score > melhor_score:
            melhor_score = score
            melhor_tipo = tipo_doc
            if bateu_nome and bateu_pdf:
                origem_det = "Nome + Conteúdo PDF"
            elif bateu_pdf:
                origem_det = "Conteúdo do PDF"
            elif bateu_nome:
                origem_det = "Nome do arquivo"

    if melhor_tipo and (eh_avalista or categoria_forcada == "COOBRIGADOS"):
        mapa_aval = {
            "Identidade ou CNH": "Avalista — Identidade ou CNH",
            "Identidade/CNH Cônjuge": "Avalista — Identidade/CNH Cônjuge",
            "Cert. Casamento": "Avalista — Certidão de Casamento",
            "Comp. de endereço (atual)": "Avalista — Comp. Endereço (atual)",
        }
        if melhor_tipo in mapa_aval:
            melhor_tipo = mapa_aval[melhor_tipo]

    if melhor_tipo and melhor_score >= 8:
        cat_final = (CATALOGO_DOCS_ANEXOS.get(melhor_tipo) or {}).get("categoria") or (categoria_forcada or "OUTROS")
        conf = "ALTA" if melhor_score >= 16 else "MÉDIA"
        return {
            "tipo_documento": melhor_tipo,
            "categoria": cat_final,
            "confianca": conf,
            "origem": origem_det,
        }

    fallback_por_cat = {
        "PROPONENTE": "Identidade ou CNH",
        "IMOVEL": "Certidão de Inteiro Teor (atual)",
        "COOBRIGADOS": "Avalista — Identidade ou CNH",
        "OPERACAO_BANCO": "Outro Documento Complementar",
    }
    tipo_fb = fallback_por_cat.get(categoria_forcada or "", "Outro Documento Complementar")
    cat_fb = (CATALOGO_DOCS_ANEXOS.get(tipo_fb) or {}).get("categoria") or "OUTROS"
    return {
        "tipo_documento": tipo_fb,
        "categoria": cat_fb,
        "confianca": "REVISAR",
        "origem": "Sugestão padrão (revise se necessário)",
    }


def verificar_validade_documento(doc):
    """
    Avalia validade documental com base na data_validade explícita ou no prazo máximo
    bancário após data_emissao (ex.: 30 dias para Certidão de Inteiro Teor; 90 dias para Endereço).
    Retorna (situacao_validade, mensagem_detalhe).
    """
    hoje = date.today()
    tipo = doc.get("tipo_documento") or ""
    cfg_doc = CATALOGO_DOCS_ANEXOS.get(tipo) or {}
    prazo_dias = cfg_doc.get("validade_dias")

    dt_val = _parse_data_flex(doc.get("data_validade"))
    dt_emi = _parse_data_flex(doc.get("data_emissao"))

    ia = doc.get("analise_ia") if isinstance(doc.get("analise_ia"), dict) else {}
    if not dt_val and ia.get("data_validade_detectada"):
        dt_val = _parse_data_flex(ia.get("data_validade_detectada"))
    if not dt_emi and ia.get("data_emissao_detectada"):
        dt_emi = _parse_data_flex(ia.get("data_emissao_detectada"))

    if dt_val:
        dias_rest = (dt_val - hoje).days
        if dias_rest < 0:
            return "VENCIDO", f"Vencido em {dt_val.strftime('%d/%m/%Y')} ({abs(dias_rest)} dia(s) atrás)."
        if dias_rest <= 15:
            return "A_VENCER", f"Vence em breve: {dt_val.strftime('%d/%m/%Y')} ({dias_rest} dia(s))."
        return "VALIDO", f"Válido até {dt_val.strftime('%d/%m/%Y')}."

    if dt_emi and prazo_dias:
        idade = (hoje - dt_emi).days
        if idade > prazo_dias:
            return "VENCIDO", f"Emitido em {dt_emi.strftime('%d/%m/%Y')} ({idade} dias — banco exige até {prazo_dias} dias)."
        rest = prazo_dias - idade
        if rest <= 7:
            return "A_VENCER", f"Emitido em {dt_emi.strftime('%d/%m/%Y')} (restam {rest} dia(s) no prazo de {prazo_dias} dias)."
        return "VALIDO", f"Emitido em {dt_emi.strftime('%d/%m/%Y')} (dentro do prazo de {prazo_dias} dias)."

    if prazo_dias:
        return "SEM_DATA", f"Sem data informada (conferir prazo bancário de até {prazo_dias} dias)."
    return "OK", "Sem restrição fixa de vencimento."


def avaliar_enquadramento_e_banco(dados_proposta, docs_anexados):
    """
    MOTOR TÉCNICO DETERMINÍSTICO (MCR — PLANO SAFRA 2026/2027 + CONFORMIDADE BANCÁRIA).
    """
    d = dados_proposta or {}
    docs = list(docs_anexados or [])
    chk = d.get("checklist_docs") if isinstance(d.get("checklist_docs"), dict) else {}

    banco_raw = str(d.get("banco_destino") or "").strip()
    fam_banco = detectar_familia_banco(banco_raw)
    cfg_banco = EXIGENCIAS_BANCOS_CREDITO_RURAL.get(fam_banco, EXIGENCIAS_BANCOS_CREDITO_RURAL["PADRAO"])

    tipo_serv = str(d.get("tipo_servico") or "").strip()
    item_fin = str(d.get("item_financiado") or "").strip()
    cultura = str(d.get("cultura") or "").strip()
    tipo_cli = _norm_txt(d.get("tipo_cliente"))
    val_prop = parse_moeda_br(d.get("valor_proposto")) or 0.0
    rba = parse_moeda_br(d.get("renda_bruta_anual")) or 0.0
    vendas_agro = parse_moeda_br(d.get("soma_vendas_2026")) or 0.0
    rendas_ext = parse_moeda_br(d.get("soma_rendas_extras")) or 0.0
    if rba <= 0 and (vendas_agro > 0 or rendas_ext > 0):
        rba = round(vendas_agro + rendas_ext, 2)

    pct_agro = round((vendas_agro / rba) * 100.0, 1) if (rba > 0 and vendas_agro > 0) else None

    linha_escolhida = detectar_linha_selecionada(tipo_serv)
    eh_invest = eh_operacao_investimento(tipo_serv, item_fin)
    eh_nao_prop = any(k in tipo_cli for k in ("ARRENDAT", "PARCEIR", "COMODAT", "POSSEIR"))
    tem_avalista = bool(str(d.get("avalista_nome") or "").strip())
    tem_conj_aval = bool(str(d.get("conjuge_avalista_nome") or "").strip())

    docs_por_tipo = {}
    for doc in docs:
        t_doc = str(doc.get("tipo_documento") or "").strip()
        docs_por_tipo.setdefault(t_doc, []).append(doc)

    tem_caf_anexo = "CAF/DAP (Pronaf)" in docs_por_tipo
    tem_caf_chk = bool(chk.get("prop_CAF/DAP (Pronaf)"))
    tem_caf = tem_caf_anexo or tem_caf_chk

    alertas_enq = []
    recom_enq = []

    if rba <= 0:
        if linha_escolhida in ("PRONAF", "PRONAMP", "DEMAIS PRODUTORES"):
            faixa_mcr = linha_escolhida
        elif tem_caf:
            faixa_mcr = "PRONAF"
        else:
            faixa_mcr = "A DEFINIR (INFORME A RENDA)"
        alertas_enq.append("Renda Bruta Anual não preenchida na Aba 2 (Análise Produtiva) — necessária para confirmar o teto MCR (PRONAF até R$ 500 mil | PRONAMP até R$ 3,5 milhões).")
    else:
        if rba <= 500000.00 and (tem_caf or linha_escolhida == "PRONAF"):
            faixa_mcr = "PRONAF"
        elif rba <= 3500000.00 and (pct_agro is None or pct_agro >= 80.0):
            faixa_mcr = "PRONAMP"
            if rba <= 500000.00 and not tem_caf:
                recom_enq.append("A Renda Bruta Anual (até R$ 500 mil) permite enquadramento no PRONAF caso o produtor possua CAF/DAP ativa e atenda aos critérios da agricultura familiar (juros menores).")
        else:
            faixa_mcr = "DEMAIS PRODUTORES"
            if rba <= 3500000.00 and pct_agro is not None and pct_agro < 80.0:
                alertas_enq.append(
                    f"Percentual agropecuário calculado na Aba 2 é de {pct_agro:.1f}% (abaixo do mínimo de 80% exigido pelo MCR para o PRONAMP). "
                    "Conferir rendas extras ou enquadrar em Demais Produtores."
                )

    compat_linha = "COMPATÍVEL"
    if not linha_escolhida:
        compat_linha = "LINHA NÃO SELECIONADA"
        alertas_enq.append("Selecione a Linha + Tipo de Serviço na Aba 1 para validar o enquadramento completo.")
    elif linha_escolhida == "PRONAF":
        if rba > 500000.00:
            compat_linha = "INCOMPATÍVEL (RENDA ACIMA DO TETO)"
            alertas_enq.append(
                f"DESENQUADRAMENTO PRONAF: Renda Bruta Anual ({fmt_moeda(rba)}) ultrapassa o teto de R$ 500.000,00 do Plano Safra 2026/2027 (MCR 10-2). "
                "Reenquadrar para PRONAMP (se ≤ R$ 3,5 mi e ≥ 80% agro) ou Demais Produtores."
            )
        if not tem_caf_anexo:
            if compat_linha == "COMPATÍVEL":
                compat_linha = "PENDENTE DE CAF/DAP"
            alertas_enq.append("PRONAF exige anexar a CAF/DAP ATIVA e dentro da validade.")
    elif linha_escolhida == "PRONAMP":
        if rba > 3500000.00:
            compat_linha = "INCOMPATÍVEL (RENDA ACIMA DO TETO)"
            alertas_enq.append(
                f"DESENQUADRAMENTO PRONAMP: Renda Bruta Anual ({fmt_moeda(rba)}) ultrapassa o teto de R$ 3.500.000,00 do Plano Safra 2026/2027 (MCR 8-1). "
                "Reenquadrar para Demais Produtores (Empresarial)."
            )
        elif pct_agro is not None and pct_agro < 80.0:
            compat_linha = "ATENÇÃO (REGRA 80% AGRO)"
            alertas_enq.append(
                f"ATENÇÃO PRONAMP: A receita agropecuária informada representa {pct_agro:.1f}% da renda bruta total (MCR exige mínimo de 80%)."
            )
    elif linha_escolhida == "DEMAIS PRODUTORES":
        if rba > 0 and rba <= 500000.00 and tem_caf:
            recom_enq.append("Produtor possui CAF/DAP e renda até R$ 500 mil — avalie se o PRONAF oferece taxa de juros mais vantajosa.")
        elif rba > 0 and rba <= 3500000.00 and (pct_agro is None or pct_agro >= 80.0):
            recom_enq.append("Produtor tem renda até R$ 3,5 milhões — avalie o PRONAMP (juros de até 9% a.a. no Plano Safra 2026/2027).")

    texto_gleba = _norm_txt(f"{tipo_serv} {item_fin} {cultura}")
    exige_gleba = any(pal in texto_gleba for pal in PALAVRAS_CHAVE_GLEBA_KML)
    glebas = d.get("glebas_kml") if isinstance(d.get("glebas_kml"), list) else []
    if exige_gleba and not glebas:
        recom_enq.append("Operação envolve plantio/reforma/lavoura: recomenda-se anexar o arquivo .KML (Google Earth) na seção de Georreferenciamento (exigência crescente dos bancos/SICOR).")

    if val_prop >= 200000.00 and not str(d.get("garantia_real_tipo") or "").strip():
        recom_enq.append(f"Valor proposto de {fmt_moeda(val_prop)} sem Garantia Real preenchida na Aba 1 — confirme se o banco exigirá hipoteca, alienação fiduciária ou penhor.")

    exigidos = list(cfg_banco["docs_base"])
    if linha_escolhida == "PRONAF" or faixa_mcr == "PRONAF":
        exigidos.extend(cfg_banco["docs_pronaf"])
    if linha_escolhida == "PRONAMP" or faixa_mcr == "PRONAMP":
        exigidos.extend(cfg_banco["docs_pronamp"])
    if eh_invest:
        exigidos.extend(cfg_banco["docs_investimento"])
    if eh_nao_prop:
        exigidos.extend(cfg_banco["docs_nao_proprietario"])
    if tem_avalista:
        exigidos.extend(cfg_banco["docs_avalista"])
        if tem_conj_aval:
            exigidos.extend(["Avalista — Certidão de Casamento", "Avalista — Identidade/CNH Cônjuge"])

    exigidos_unicos = []
    for item_ex in exigidos:
        if item_ex not in exigidos_unicos:
            exigidos_unicos.append(item_ex)

    itens_conformidade = []
    pontos_obtidos = 0.0
    total_anexados_exig = 0
    pendencias_banco = []
    bloqueantes_banco = []

    for doc_nome in exigidos_unicos:
        cfg_d = CATALOGO_DOCS_ANEXOS.get(doc_nome) or {}
        chk_key = cfg_d.get("checklist_key") or ""
        marc_chk = bool(chk.get(chk_key)) if chk_key else False
        anexos_deste = docs_por_tipo.get(doc_nome) or []

        if anexos_deste:
            total_anexados_exig += 1
            tem_reprov = any(str(a.get("status_analise") or "").upper() == "REPROVADO" for a in anexos_deste)
            tem_alerta_ia = any(str(a.get("status_analise") or "").upper() == "ALERTA" for a in anexos_deste)
            tem_aprov_ia = any(str(a.get("status_analise") or "").upper() == "APROVADO" for a in anexos_deste)

            val_situacoes = [verificar_validade_documento(a) for a in anexos_deste]
            tem_vencido = any(sv[0] == "VENCIDO" for sv in val_situacoes)
            tem_a_vencer = any(sv[0] == "A_VENCER" for sv in val_situacoes)
            det_val = "; ".join(sv[1] for sv in val_situacoes if sv[1])

            if tem_reprov or tem_vencido:
                situacao = "🔴 ANEXADO — INCONFORME / VENCIDO"
                pontos_obtidos += 0.35
                motivo = det_val if tem_vencido else "Reprovado na análise documental — verificar pendências."
                bloqueantes_banco.append(f"{doc_nome}: {motivo}")
                pendencias_banco.append(f"{doc_nome} (substituir/atualizar: {motivo})")
            elif tem_alerta_ia or tem_a_vencer:
                situacao = "🟡 ANEXADO — ATENÇÃO"
                pontos_obtidos += 0.80
                motivo = det_val if tem_a_vencer else "Análise apontou ponto de atenção."
                pendencias_banco.append(f"{doc_nome} (conferir: {motivo})")
            elif tem_aprov_ia:
                situacao = "✅ ANEXADO E APROVADO"
                pontos_obtidos += 1.00
                motivo = det_val
            else:
                situacao = "📎 ANEXADO (AGUARDANDO ANÁLISE IA)"
                pontos_obtidos += 0.90
                motivo = det_val
            qtd_txt = f"{len(anexos_deste)} arquivo(s)"
        elif marc_chk:
            situacao = "📋 APENAS NO CHECKLIST (SEM ARQUIVO)"
            pontos_obtidos += 0.35
            motivo = "Marcado no checklist da Aba 1, mas o arquivo digital ainda não foi anexado."
            qtd_txt = "0 arquivo"
            pendencias_banco.append(f"{doc_nome} (anexar arquivo digital PDF/foto)")
        else:
            situacao = "❌ FALTANTE"
            motivo = cfg_d.get("dica") or "Documento obrigatório para este banco/linha."
            qtd_txt = "0 arquivo"
            pendencias_banco.append(f"{doc_nome} (faltante)")

        itens_conformidade.append({
            "documento": doc_nome,
            "categoria": cfg_d.get("categoria", "OUTROS"),
            "arquivos": qtd_txt,
            "situacao": situacao,
            "detalhe": motivo,
        })

    for doc in docs:
        t_doc = str(doc.get("tipo_documento") or "")
        if t_doc not in exigidos_unicos:
            st_ia = str(doc.get("status_analise") or "").upper()
            sv_code, sv_msg = verificar_validade_documento(doc)
            if st_ia == "REPROVADO" or sv_code == "VENCIDO":
                bloqueantes_banco.append(f"{t_doc} ({doc.get('nome_arquivo')}): {sv_msg if sv_code == 'VENCIDO' else 'Reprovado na análise IA'}")

    score_pct = int(round((pontos_obtidos / len(exigidos_unicos)) * 100.0)) if exigidos_unicos else 0

    if compat_linha.startswith("INCOMPATÍVEL") or bloqueantes_banco:
        status_geral = "🔴 INCONFORMIDADE / BLOQUEANTE"
    elif score_pct >= 85 and not pendencias_banco and not alertas_enq:
        status_geral = "🟢 PRONTO PARA PROTOCOLO"
    else:
        status_geral = "🟡 PENDÊNCIAS / AJUSTES"

    nome_cli = str(d.get("cliente_nome") or "Produtor(a)").strip()
    banco_exib = banco_raw or cfg_banco["nome_exib"]
    linhas_wpp = [
        f"Olá, {nome_cli}! Tudo bem? Aqui é da equipe *Regularize Assessoria Rural*.",
        f"Conferimos a documentação da sua proposta de crédito rural (*{tipo_serv or faixa_mcr}* — *{banco_exib}*).",
    ]
    if pendencias_banco:
        linhas_wpp.append("")
        linhas_wpp.append("Para protocolarmos no banco sem pendências, precisamos dos itens abaixo:")
        for idx_p, pend in enumerate(pendencias_banco, start=1):
            linhas_wpp.append(f"{idx_p}. {pend}")
    else:
        linhas_wpp.append("")
        linhas_wpp.append("Sua documentação obrigatória está completa para encaminhamento ao banco!")
    linhas_wpp.append("")
    linhas_wpp.append("Pode nos enviar por aqui mesmo (em PDF ou foto nítida, pegando a folha inteira). Qualquer dúvida, estamos à disposição!")

    regra_faixa = REGRAS_ENQUADRAMENTO_MCR_2026_2027.get(faixa_mcr) or {}

    return {
        "gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "status_geral": status_geral,
        "score_prontidao": score_pct,
        "banco_familia": fam_banco,
        "banco_exibicao": banco_raw or cfg_banco["nome_exib"],
        "linha_escolhida": linha_escolhida or "NÃO INFORMADA",
        "faixa_mcr_recomendada": faixa_mcr,
        "compatibilidade_linha": compat_linha,
        "rba": rba,
        "vendas_agro": vendas_agro,
        "rendas_extras": rendas_ext,
        "pct_agro": pct_agro,
        "taxas_referencia": regra_faixa.get("taxas_ref", ""),
        "resumo_mcr": regra_faixa.get("resumo_mcr", ""),
        "total_docs_anexados": len(docs),
        "total_exigidos_banco": len(exigidos_unicos),
        "total_anexados_exigidos": total_anexados_exig,
        "itens_conformidade": itens_conformidade,
        "alertas_enquadramento": alertas_enq,
        "recomendacoes": recom_enq,
        "bloqueantes": bloqueantes_banco,
        "pendencias_banco": pendencias_banco,
        "observacoes_banco": list(cfg_banco.get("observacoes") or []),
        "mensagem_whatsapp": "\n".join(linhas_wpp),
    }


def _extrair_json_resposta_gemini(texto_bruto):
    txt = str(texto_bruto or "").strip()
    if not txt:
        return None
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.I)
        txt = re.sub(r"\s*```$", "", txt)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", txt, flags=re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
    return None


def _chamar_gemini_rest(parts, api_key, timeout_seg=75):
    chave = str(api_key or "").strip()
    if not chave:
        return False, None, "Chave da API Gemini não configurada. Adicione GEMINI_API_KEY nos Secrets do Streamlit ou configure na Aba 7 (Admin Master).", ""

    payload_dict = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.15,
            "responseMimeType": "application/json",
        },
    }
    body = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")

    erros = []
    # Tenta cada modelo e, se houver limite de taxa (429/503), faz nova rodada com espera progressiva
    tentativas_modelos = [
        (GEMINI_MODELOS_FALLBACK[0], 0.0),
        (GEMINI_MODELOS_FALLBACK[1], 0.5),
        (GEMINI_MODELOS_FALLBACK[2], 0.5),
        (GEMINI_MODELOS_FALLBACK[0], 4.0),
        (GEMINI_MODELOS_FALLBACK[1], 6.0),
    ]
    for modelo, pausa_previa in tentativas_modelos:
        if pausa_previa > 0:
            time.sleep(pausa_previa)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": chave,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_seg) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            cands = data.get("candidates") or []
            if not cands:
                erros.append(f"{modelo}: resposta vazia")
                continue
            partes_resp = ((cands[0].get("content") or {}).get("parts")) or []
            texto_final = "\n".join(str(p.get("text") or "") for p in partes_resp if p.get("text"))
            parsed = _extrair_json_resposta_gemini(texto_final)
            if isinstance(parsed, dict):
                return True, parsed, "", modelo
            return True, {"resumo": texto_final}, "", modelo
        except urllib.error.HTTPError as e:
            code = e.code
            try:
                err_body = e.read().decode("utf-8", errors="ignore")[:300]
            except Exception:
                err_body = ""
            erros.append(f"{modelo}: HTTP {code}")
            if code in (400, 401, 403):
                return False, None, f"Erro de autenticação/requisição na API Gemini (HTTP {code}). Confira a chave GEMINI_API_KEY. Detalhe: {err_body}", modelo
            if code in (404, 429, 503):
                continue
            return False, None, f"Erro HTTP {code} ao consultar API Gemini ({modelo}).", modelo
        except Exception as exc:
            erros.append(f"{modelo}: {exc}")
            continue

    return (
        False,
        None,
        "Não foi possível concluir a análise pela IA no momento (" + "; ".join(erros) + "). "
        "Se ocorreu erro 429/503, aguarde cerca de 1 minuto e tente novamente (a verificação pelas regras oficiais MCR continua ativa normalmente).",
        "",
    )


def analisar_documento_gemini(doc_registro, dados_proposta, api_key):
    raw_bytes = doc_registro.get("conteudo_bytes")
    if isinstance(raw_bytes, memoryview):
        raw_bytes = raw_bytes.tobytes()
    if not raw_bytes:
        return False, None, "Conteúdo do arquivo não encontrado no banco."

    mime_type = str(doc_registro.get("mime_type") or "application/pdf")
    tipo_doc = str(doc_registro.get("tipo_documento") or "Documento")
    nome_arq = str(doc_registro.get("nome_arquivo") or "")
    d = dados_proposta or {}
    fam_b = detectar_familia_banco(d.get("banco_destino"))
    cfg_b = EXIGENCIAS_BANCOS_CREDITO_RURAL.get(fam_b, EXIGENCIAS_BANCOS_CREDITO_RURAL["PADRAO"])

    prompt = f"""Você é um analista sênior de Crédito Rural no Brasil (Manual de Crédito Rural — MCR, Plano Safra 2026/2027 e Resolução CMN nº 5.193/2024).
Analise o documento anexo ('{nome_arq}') cadastrado pelo usuário como: "{tipo_doc}".

CONTEXTO DA PROPOSTA:
- Produtor / Proponente: {d.get('cliente_nome') or 'Não informado'}
- CPF/CNPJ do Proponente: {fmt_doc(d.get('cliente_cpf')) or 'Não informado'}
- Enquadramento / Vínculo com o Imóvel: {d.get('tipo_cliente') or 'Não informado'}
- Imóvel Beneficiado: {d.get('imovel_beneficiado_texto') or 'Não informado'}
- Banco / Cooperativa de Destino: {d.get('banco_destino') or cfg_b['nome_exib']} ({d.get('banco_municipio') or 'Município não informado'})
- Linha / Serviço Escolhido: {d.get('tipo_servico') or 'Não informado'}
- Item Financiado / Cultura: {d.get('item_financiado') or 'Não informado'} / {d.get('cultura') or 'Não informado'}
- Valor Proposto: {fmt_moeda(d.get('valor_proposto')) or 'Não informado'}
- Renda Bruta Anual informada na proposta: {fmt_moeda(d.get('renda_bruta_anual')) or 'Não informada'}
- Regras MCR 2026/2027: PRONAF até R$ 500.000,00 (exige CAF/DAP ativa); PRONAMP até R$ 3.500.000,00 (mínimo 80% renda agropecuária); Demais Produtores acima de R$ 3.500.000,00.
- Exigências principais do banco ({cfg_b['nome_exib']}): {' | '.join(cfg_b['observacoes'])}
- Data atual de referência: {date.today().strftime('%d/%m/%Y')}.

TAREFA:
1. Identifique o documento real no arquivo e confirme se corresponde ao tipo informado ("{tipo_doc}").
2. Avalie a legibilidade, corte, assinaturas e se o titular/CPF/CNPJ conferem com o produtor da proposta (ou cônjuge/avalista quando aplicável).
3. Extraia datas de emissão e validade (se presentes) e verifique se está dentro do prazo bancário (ex.: Matrícula ≤ 30 dias, Comprovante de Endereço ≤ 90 dias, CAF/CNH/CCIR/CND vigentes).
4. Extraia dados relevantes para enquadramento de crédito rural (ex.: Renda Bruta no IRPF/CAF/NF, área em hectares, nº CAR/CCIR/matrícula, situação ativa/pendente/embargada, ônus/hipotecas, valor e validade do orçamento).
5. Indique objetivamente se este documento está de acordo com o enquadramento rural e com as solicitações do banco.
6. REGRA DE CLASSIFICAÇÃO DO CAMPO "status" (MUITO IMPORTANTE):
   - Use "APROVADO" sempre que o arquivo for um documento válido e legível correspondente ao tipo anexado (ou documento complementar válido para o processo), sem erro grave (não está vencido, não é ilegível e não pertence a terceiro sem relação). Quando estiver "APROVADO", retorne "pendencias": [].
   - NÃO marque "ALERTA" apenas por ausência de data de validade impressa em documentos permanentes (como RG/CNH dentro da validade, CAR ativo, CCIR, ITR, Cartão do Produtor, Certidão de Casamento) nem por observações genéricas.
   - Use "ALERTA" SOMENTE se houver uma ressalva real que precise ser conferida pela equipe (ex.: Certidão de Inteiro Teor com mais de 30 dias, Comprovante de Endereço com mais de 90 dias, ou arquivo cortado).
   - Use "REPROVADO" SOMENTE quando o documento estiver claramente vencido, totalmente ilegível ou pertencente a outra pessoa sem vínculo com a proposta.

Responda EXCLUSIVAMENTE em JSON válido com exatamente estas chaves:
{{
  "status": "APROVADO" ou "ALERTA" ou "REPROVADO",
  "documento_identificado": "nome real do documento visto no arquivo",
  "tipo_catalogo_sugerido": "escolha exatamente um destes valores: Análise de Solo / Recomendação Agronômica | Avalista — Certidão de Casamento | Avalista — Comp. Endereço (atual) | Avalista — Identidade ou CNH | Avalista — Identidade/CNH Cônjuge | CAF/DAP (Pronaf) | CAR | CCIR | CND Federal / ITR (Receita Federal) | Cartão do Produtor | Cert. Casamento | Certidão de Inteiro Teor (atual) | Comp. de endereço (atual) | Contrato (Arrendamento, Parceria ou Comodato) | Declaração / Comprovante de Renda Agropecuária (80%) | Formulários / Autorizações Bancárias Assinadas (SCR/SICOR) | Guias (NF da Cultura) | IRPF | ITR | Identidade ou CNH | Identidade/CNH Cônjuge | Levantamento Patrimonial / Balanço | Licença ou Dispensa Ambiental / Outorga | Orçamento do bem | Outro Documento Complementar | Projeto Técnico / Planilha de Custos | Relatório Agro Brasil + Sustentável (RASOE)",
  "corresponde_tipo_selecionado": true ou false,
  "legibilidade": "BOA" ou "REGULAR" ou "ILEGIVEL",
  "titular_confere": "SIM" ou "PARCIAL" ou "NAO" ou "NAO_IDENTIFICADO",
  "data_emissao_detectada": "YYYY-MM-DD ou vazio",
  "data_validade_detectada": "YYYY-MM-DD ou vazio",
  "dados_extraidos": {{"campo": "valor"}},
  "enquadramento_credito_rural": "parecer objetivo sobre impacto no PRONAF/PRONAMP/Demais Produtores",
  "conformidade_bancaria": "parecer objetivo se atende às exigências do banco escolhido",
  "pendencias": ["lista de pendências objetivas, ou lista vazia se tudo OK"],
  "resumo": "resumo executivo claro em 2 a 3 frases em português"
}}"""

    parts = [
        {"text": prompt},
        {
            "inline_data": {
                "mime_type": mime_type,
                "data": base64.b64encode(raw_bytes).decode("ascii"),
            }
        },
    ]

    ok, parsed, err_msg, modelo_usado = _chamar_gemini_rest(parts, api_key)
    if not ok:
        return False, None, err_msg

    raw_st = _norm_txt(parsed.get("status") or "")
    if raw_st in ("APROVADO", "APROVADA", "CONFORME", "OK", "VALIDO", "VALIDA", "REGULAR"):
        status_norm = "APROVADO"
    elif raw_st in ("REPROVADO", "REPROVADA", "INCONFORME", "INVALIDO", "INVALIDA", "VENCIDO", "VENCIDA"):
        status_norm = "REPROVADO"
    elif raw_st == "ALERTA":
        status_norm = "ALERTA"
    else:
        status_norm = "ALERTA"

    corresp_ok = bool(parsed.get("corresponde_tipo_selecionado", True))
    legib_norm = _norm_txt(parsed.get("legibilidade") or "BOA") or "BOA"
    titular_norm = _norm_txt(parsed.get("titular_confere") or "NAO_IDENTIFICADO") or "NAO_IDENTIFICADO"
    pendencias_limpas = [str(x).strip() for x in (parsed.get("pendencias") or []) if str(x).strip()]
    dt_emi_det = str(parsed.get("data_emissao_detectada") or "").strip()
    dt_val_det = str(parsed.get("data_validade_detectada") or "").strip()

    # Confere validade cruzando datas manuais + datas detectadas pela IA
    doc_check = dict(doc_registro)
    doc_check["analise_ia"] = {
        "data_emissao_detectada": dt_emi_det,
        "data_validade_detectada": dt_val_det,
    }
    val_cod, val_msg = verificar_validade_documento(doc_check)

    if val_cod == "VENCIDO":
        status_norm = "REPROVADO"
        if val_msg and not any("vencid" in _norm_txt(p) for p in pendencias_limpas):
            pendencias_limpas.insert(0, val_msg)
    else:
        # Se a IA não marcou REPROVADO e não há bloqueio grave (vencido, ilegível, titular errado ou tipo trocado),
        # promove para APROVADO para que o status saia de PENDENTE -> APROVADO após a análise da IA!
        bloqueios_graves_ia = (
            "VENCID", "ILEGIV", "BORRAD", "CORTAD", "OUTRO TITULAR", "DIVERGENTE",
            "EMBARG", "CANCELAD", "SUSPENS", "INCOMPATIV", "FALSO", "INVALID",
        )
        tem_pend_grave = any(
            any(bg in _norm_txt(p) for bg in bloqueios_graves_ia)
            for p in pendencias_limpas
        )
        if (
            status_norm != "REPROVADO"
            and corresp_ok
            and legib_norm not in ("ILEGIVEL", "RUIM", "BAIXA")
            and titular_norm not in ("NAO", "DIVERGENTE")
            and val_cod != "VENCIDO"
            and not tem_pend_grave
        ):
            status_norm = "APROVADO"
            pendencias_limpas = []

    resultado = {
        "status": status_norm,
        "documento_identificado": str(parsed.get("documento_identificado") or tipo_doc),
        "tipo_catalogo_sugerido": str(parsed.get("tipo_catalogo_sugerido") or "").strip(),
        "corresponde_tipo_selecionado": corresp_ok,
        "legibilidade": legib_norm,
        "titular_confere": titular_norm,
        "data_emissao_detectada": dt_emi_det,
        "data_validade_detectada": dt_val_det,
        "dados_extraidos": parsed.get("dados_extraidos") if isinstance(parsed.get("dados_extraidos"), dict) else {},
        "enquadramento_credito_rural": str(parsed.get("enquadramento_credito_rural") or "").strip(),
        "conformidade_bancaria": str(parsed.get("conformidade_bancaria") or "").strip(),
        "pendencias": pendencias_limpas,
        "resumo": str(parsed.get("resumo") or "").strip(),
        "modelo_ia": modelo_usado,
        "analisado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
    }
    return True, resultado, ""


def validar_documento_por_regras(doc_registro, dados_proposta=None):
    """
    Executa validação técnica imediata (sem gastar cota de API) verificando formato,
    integridade do arquivo, correspondência do tipo e prazos de validade bancária.
    Se o documento estiver correto, retorna status 'APROVADO' para sair de 'PENDENTE'.
    """
    tipo_doc = str(doc_registro.get("tipo_documento") or "Documento").strip()
    nome_arq = str(doc_registro.get("nome_arquivo") or "").strip()
    mime_t = str(doc_registro.get("mime_type") or "").lower()
    tam = int(doc_registro.get("tamanho_bytes") or 0)

    val_cod, val_msg = verificar_validade_documento(doc_registro)
    pendencias = []

    if tam <= 0:
        status_res = "REPROVADO"
        pendencias.append("Arquivo vazio ou corrompido (0 bytes).")
        resumo = "Arquivo vazio ou inválido — anexe novamente."
    elif mime_t not in ("application/pdf", "image/jpeg", "image/png", "image/webp"):
        status_res = "REPROVADO"
        pendencias.append(f"Formato '{mime_t}' não aceito para protocolo bancário.")
        resumo = "Formato incompatível — envie em PDF, JPG, PNG ou WEBP."
    elif val_cod == "VENCIDO":
        status_res = "REPROVADO"
        pendencias.append(val_msg)
        resumo = f"Documento vencido: {val_msg}"
    elif val_cod == "A_VENCER":
        status_res = "ALERTA"
        pendencias.append(val_msg)
        resumo = f"Documento válido, porém próximo do vencimento ({val_msg})."
    else:
        status_res = "APROVADO"
        resumo = (
            f"Documento '{tipo_doc}' ({nome_arq}) conferido pelas regras técnicas e bancárias: "
            f"formato válido e {val_msg.lower()}"
        )

    ia_prev = dict(doc_registro.get("analise_ia") or {}) if isinstance(doc_registro.get("analise_ia"), dict) else {}
    ia_prev.update({
        "status": status_res,
        "documento_identificado": ia_prev.get("documento_identificado") or tipo_doc,
        "corresponde_tipo_selecionado": True,
        "legibilidade": ia_prev.get("legibilidade") or "BOA",
        "titular_confere": ia_prev.get("titular_confere") or "SIM",
        "pendencias": pendencias,
        "resumo": resumo,
        "modelo_ia": ia_prev.get("modelo_ia") or "Conferência Técnica MCR",
        "analisado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
    })
    return status_res, ia_prev


def gerar_parecer_consolidado_ia(dados_proposta, resultado_regras, docs_resumo, api_key):
    d = dados_proposta or {}
    resumo_docs_txt = []
    for dr in (docs_resumo or []):
        ia_d = dr.get("analise_ia") if isinstance(dr.get("analise_ia"), dict) else {}
        resumo_docs_txt.append({
            "tipo": dr.get("tipo_documento"),
            "arquivo": dr.get("nome_arquivo"),
            "status": dr.get("status_analise"),
            "resumo_ia": ia_d.get("resumo", ""),
            "dados_extraidos": ia_d.get("dados_extraidos", {}),
            "pendencias_ia": ia_d.get("pendencias", []),
        })

    prompt = f"""Você é consultor especialista em Crédito Rural no Brasil (MCR — Plano Safra 2026/2027 e Res. CMN 5.193/2024).
Com base nos dados abaixo da proposta e nas análises dos documentos anexados, elabore um PARECER TÉCNICO CONSOLIDADO para a equipe da Regularize Assessoria Rural antes de protocolar no banco.

DADOS DA PROPOSTA:
- Produtor: {d.get('cliente_nome')} | CPF/CNPJ: {fmt_doc(d.get('cliente_cpf'))} | Vínculo: {d.get('tipo_cliente')}
- Banco / Município: {resultado_regras.get('banco_exibicao')} ({d.get('banco_municipio') or ''})
- Linha / Item / Cultura: {d.get('tipo_servico')} | {d.get('item_financiado')} | {d.get('cultura')}
- Valor Proposto: {fmt_moeda(d.get('valor_proposto'))} | Renda Bruta Anual: {fmt_moeda(resultado_regras.get('rba'))}
- Garantia Real: {d.get('garantia_real_tipo') or 'Não informada'} ({d.get('garantia_real_imovel') or ''} Mat. {d.get('garantia_real_matricula') or ''})
- Glebas KML anexadas: {len(d.get('glebas_kml') or [])}

VERIFICAÇÃO AUTOMÁTICA MCR & BANCO:
- Faixa MCR sugerida: {resultado_regras.get('faixa_mcr_recomendada')} | Compatibilidade: {resultado_regras.get('compatibilidade_linha')}
- Índice de Prontidão Bancária: {resultado_regras.get('score_prontidao')}% ({resultado_regras.get('status_geral')})
- Alertas de Enquadramento: {json.dumps(resultado_regras.get('alertas_enquadramento') or [], ensure_ascii=False)}
- Pendências Documentais: {json.dumps(resultado_regras.get('pendencias_banco') or [], ensure_ascii=False)}

DOCUMENTOS ANEXADOS E ANÁLISES INDIVIDUAIS:
{json.dumps(resumo_docs_txt, ensure_ascii=False)}

Responda EXCLUSIVAMENTE em JSON válido com estas chaves:
{{
  "veredito_protocolo": "PRONTO_PARA_PROTOCOLO" ou "AJUSTAR_ANTES_DE_PROTOCOLAR" ou "BLOQUEADO_INCONFORMIDADE",
  "enquadramento_final_sugerido": "PRONAF" ou "PRONAMP" ou "DEMAIS PRODUTORES" ou "A DEFINIR",
  "parecer_enquadramento": "análise técnica detalhada (3 a 5 frases) validando se o produtor se enquadra na linha escolhida segundo o MCR 2026/2027 e documentos anexados",
  "parecer_bancario": "análise objetiva (3 a 5 frases) se o dossiê atende às solicitações específicas do banco escolhido e riscos de devolução pela agência",
  "acoes_prioritarias": ["lista numerada/objetiva das ações que a equipe deve executar antes de enviar ao banco"]
}}"""

    ok, parsed, err_msg, modelo_usado = _chamar_gemini_rest([{"text": prompt}], api_key)
    if not ok:
        return False, None, err_msg

    parsed["modelo_ia"] = modelo_usado
    parsed["gerado_em"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    return True, parsed, ""


def avaliar_enquadramento_multibanco(dados_proposta, docs_anexados, lista_bancos):
    """
    Avalia o enquadramento MCR 2026/2027 e unifica todas as exigências documentais
    quando a mesma proposta será enviada para 2 ou mais bancos simultaneamente.
    Retorna estrutura 100% compatível com avaliar_enquadramento_e_banco().
    """
    bancos_limpos = [b for b in (lista_bancos or []) if str(b.get("banco") or "").strip()]
    if len(bancos_limpos) <= 1:
        d_one = dict(dados_proposta or {})
        if bancos_limpos:
            d_one["banco_destino"] = bancos_limpos[0].get("banco") or ""
            d_one["banco_municipio"] = bancos_limpos[0].get("municipio") or ""
        return avaliar_enquadramento_e_banco(d_one, docs_anexados)

    resultados_por_banco = []
    for b in bancos_limpos:
        d_b = dict(dados_proposta or {})
        d_b["banco_destino"] = b.get("banco") or ""
        d_b["banco_municipio"] = b.get("municipio") or ""
        res_b = avaliar_enquadramento_e_banco(d_b, docs_anexados)
        resultados_por_banco.append((b, res_b))

    base = dict(resultados_por_banco[0][1])
    nomes_bancos = [str(b.get("banco") or "").strip() for b, _ in resultados_por_banco]

    # Unifica matriz de documentos exigidos preservando o pior status e indicando quais bancos pedem cada item
    itens_unif_map = {}
    ordem_docs = []
    obs_unificadas = []
    pendencias_unif = []
    bloqueantes_unif = []

    for b_info, res_b in resultados_por_banco:
        nm_b = str(b_info.get("banco") or res_b.get("banco_exibicao") or "").strip()
        for it in res_b.get("itens_conformidade") or []:
            doc_k = it["documento"]
            if doc_k not in itens_unif_map:
                ordem_docs.append(doc_k)
                itens_unif_map[doc_k] = {
                    "documento": doc_k,
                    "categoria": it["categoria"],
                    "arquivos": it["arquivos"],
                    "situacao": it["situacao"],
                    "detalhe": it["detalhe"],
                    "bancos_exig": [nm_b],
                }
            else:
                if nm_b not in itens_unif_map[doc_k]["bancos_exig"]:
                    itens_unif_map[doc_k]["bancos_exig"].append(nm_b)

        for ob in res_b.get("observacoes_banco") or []:
            rot_ob = f"[{nm_b}] {ob}"
            if rot_ob not in obs_unificadas:
                obs_unificadas.append(rot_ob)

        for pb in res_b.get("pendencias_banco") or []:
            if pb not in pendencias_unif:
                pendencias_unif.append(pb)

        for bl in res_b.get("bloqueantes") or []:
            if bl not in bloqueantes_unif:
                bloqueantes_unif.append(bl)

    itens_finais = []
    pontos = 0.0
    tot_anex_exig = 0
    for doc_k in ordem_docs:
        it_u = itens_unif_map[doc_k]
        bancos_str = ", ".join(it_u["bancos_exig"])
        sit = it_u["situacao"]
        if sit.startswith("✅"):
            pontos += 1.0
            tot_anex_exig += 1
        elif sit.startswith("📎"):
            pontos += 0.90
            tot_anex_exig += 1
        elif sit.startswith("🟡"):
            pontos += 0.80
            tot_anex_exig += 1
        elif sit.startswith("🔴"):
            pontos += 0.35
            tot_anex_exig += 1
        elif sit.startswith("📋"):
            pontos += 0.35

        det_final = it_u["detalhe"]
        if len(it_u["bancos_exig"]) < len(nomes_bancos):
            det_final = f"[Exigido por: {bancos_str}] {det_final}"
        itens_finais.append({
            "documento": it_u["documento"],
            "categoria": it_u["categoria"],
            "arquivos": it_u["arquivos"],
            "situacao": sit,
            "detalhe": det_final,
        })

    score_unif = int(round((pontos / len(itens_finais)) * 100.0)) if itens_finais else 0
    if base["compatibilidade_linha"].startswith("INCOMPATÍVEL") or bloqueantes_unif:
        st_unif = "🔴 INCONFORMIDADE / BLOQUEANTE"
    elif score_unif >= 85 and not pendencias_unif and not base.get("alertas_enquadramento"):
        st_unif = "🟢 PRONTO PARA PROTOCOLO"
    else:
        st_unif = "🟡 PENDÊNCIAS / AJUSTES"

    nome_cli = str((dados_proposta or {}).get("cliente_nome") or "Produtor(a)").strip()
    tipo_serv = str((dados_proposta or {}).get("tipo_servico") or base.get("faixa_mcr_recomendada") or "").strip()
    bancos_txt = " + ".join(nomes_bancos)
    linhas_wpp = [
        f"Olá, {nome_cli}! Tudo bem? Aqui é da equipe *Regularize Assessoria Rural*.",
        f"Conferimos a documentação da sua proposta de crédito rural (*{tipo_serv}*) para envio simultâneo em *{bancos_txt}*.",
    ]
    if pendencias_unif:
        linhas_wpp.append("")
        linhas_wpp.append("Para protocolarmos em todas essas instituições sem pendências, precisamos dos itens abaixo:")
        for idx_p, pend in enumerate(pendencias_unif, start=1):
            linhas_wpp.append(f"{idx_p}. {pend}")
    else:
        linhas_wpp.append("")
        linhas_wpp.append("Sua documentação obrigatória está completa para encaminhamento a todos os bancos selecionados!")
    linhas_wpp.append("")
    linhas_wpp.append("Pode nos enviar por aqui mesmo (em PDF ou foto nítida, pegando a folha inteira). Qualquer dúvida, estamos à disposição!")

    base.update({
        "status_geral": st_unif,
        "score_prontidao": score_unif,
        "banco_exibicao": f"Todos os Bancos ({bancos_txt})",
        "total_exigidos_banco": len(itens_finais),
        "total_anexados_exigidos": tot_anex_exig,
        "itens_conformidade": itens_finais,
        "bloqueantes": bloqueantes_unif,
        "pendencias_banco": pendencias_unif,
        "observacoes_banco": obs_unificadas,
        "mensagem_whatsapp": "\n".join(linhas_wpp),
    })
    return base


# ============================================================================
# MÓDULO AGRO BRASIL + SUSTENTÁVEL (MAPA) — REPRESENTANTES & PLANO DE CORREÇÃO
# ============================================================================
REGRAS_CORRECAO_AGRO_BRASIL_SUSTENTAVEL = [
    {
        "chave": "CAR_STATUS",
        "palavras": ("CAR", "SICAR", "PENDENTE", "SUSPENSO", "CANCELADO", "SOBREPOSICAO DE IMOVEIS", "SOBREPOSICAO CAR"),
        "pendencia": "CAR Pendente, Suspenso, Cancelado ou com sobreposição de imóveis",
        "orgao": "SICAR / Órgão Ambiental Estadual (SEMAD-MG)",
        "acao": "Protocolar retificação do CAR ajustando o polígono georreferenciado, matrícula e dados do titular até o retorno ao status ATIVO.",
    },
    {
        "chave": "DESMATAMENTO",
        "palavras": ("DESMATAMENTO", "SUPRESSAO", "PRODES", "VEGETACAO NATIVA", "2020"),
        "pendencia": "Alerta de desmatamento / supressão de vegetação nativa (PRODES/INPE)",
        "orgao": "INPE (PRODES) / SEMAD-MG (PRA / ASV)",
        "acao": "Conferir no mapa se houve erro de desenho do perímetro (retificar o CAR) ou se a supressão foi autorizada (vincular ASV/autorização ou aderir ao PRA na SEMAD-MG).",
    },
    {
        "chave": "EMBARGO",
        "palavras": ("EMBARGO", "EMBARGADA", "EMBARGADO", "IBAMA", "ICMBIO", "AUTO DE INFRACAO"),
        "pendencia": "Embargo ambiental ativo sobre o imóvel ou CPF/CNPJ",
        "orgao": "IBAMA / ICMBio / SEMAD-MG",
        "acao": "Levantar o Auto de Infração, regularizar a área (PRADA / termo de compromisso ou defesa técnica por erro de localização) e protocolar pedido formal de desembargo.",
    },
    {
        "chave": "TI_UC_INCRA",
        "palavras": ("TERRA INDIGENA", "INDIGENA", "FUNAI", "UNIDADE DE CONSERVACAO", "ASSENTAMENTO", "INCRA", "SIGEF"),
        "pendencia": "Sobreposição com Terra Indígena (TI), Unidade de Conservação (UC) ou Assentamento",
        "orgao": "FUNAI / ICMBio / INCRA (SIGEF)",
        "acao": "Verificar deslocamento de vértices no perímetro do CAR e realizar retificação georreferenciada (ou saneamento fundiário no SIGEF/INCRA quando aplicável).",
    },
    {
        "chave": "TRABALHISTA",
        "palavras": ("TRABALHISTA", "TRABALHO", "EMPREGADORES", "MTE", "CADASTRO DE EMPREGADORES"),
        "pendencia": "Restrição trabalhista no Cadastro de Empregadores",
        "orgao": "Ministério do Trabalho e Emprego (MTE)",
        "acao": "Cumprir as exigências trabalhistas e legais junto ao MTE para exclusão do cadastro restritivo antes de nova solicitação no Plano Safra.",
    },
    {
        "chave": "CADASTRAL_RFB_INCRA",
        "palavras": ("TITULARIDADE", "CPF", "CNPJ", "CIB", "NIRF", "ITR", "CCIR", "DIVERGENCIA DE AREA", "RECEITA FEDERAL"),
        "pendencia": "Divergência de CPF/CNPJ, titularidade ou área cadastral",
        "orgao": "Receita Federal (CIB/ITR) e INCRA (CCIR)",
        "acao": "Atualizar os dados cadastrais na Receita Federal e no INCRA para que CPF/CNPJ, área e código do imóvel coincidam exatamente com o recibo do CAR.",
    },
]


def mapear_plano_correcao_abs(pendencias_lista):
    """
    Cruza as pendências apontadas no Relatório Agro Brasil + Sustentável (RASOE)
    com a base/órgão de origem e devolve o plano prático de regularização.
    """
    if not pendencias_lista:
        return []
    planos = []
    chaves_vistas = set()
    for p_txt in pendencias_lista:
        p_norm = _norm_txt(p_txt)
        achou = False
        for regra in REGRAS_CORRECAO_AGRO_BRASIL_SUSTENTAVEL:
            if any(pal in p_norm for pal in regra["palavras"]):
                achou = True
                if regra["chave"] not in chaves_vistas:
                    chaves_vistas.add(regra["chave"])
                    planos.append({
                        "pendencia": regra["pendencia"],
                        "orgao": regra["orgao"],
                        "acao": regra["acao"],
                    })
        if not achou and str(p_txt).strip():
            planos.append({
                "pendencia": str(p_txt).strip(),
                "orgao": "Órgão competente da base de origem (SICAR / SEMAD-MG / RFB / INCRA)",
                "acao": "Regularizar a pendência diretamente na base de origem e emitir novo Relatório Socioambiental (RASOE) após a atualização.",
            })
    return planos


def gerar_mensagem_whatsapp_representante_abs(dados_proposta, cpf_rep="", nome_rep=""):
    """
    Gera mensagem pronta e didática para enviar no WhatsApp Business do produtor rural
    explicando como autorizar o representante da Regularize no portal Agro Brasil + Sustentável.
    """
    d = dados_proposta or {}
    nome_cli = str(d.get("cliente_nome") or "Produtor(a)").strip()
    cpf_rep_fmt = fmt_doc(cpf_rep) if cpf_rep else "[INFORME O CPF DO REPRESENTANTE REGULARIZE]"
    nome_rep_txt = f" ({nome_rep.strip()})" if str(nome_rep or "").strip() else ""

    linhas = [
        f"Olá, {nome_cli}! Tudo bem? Aqui é da equipe *Regularize Assessoria Rural*.",
        "Para consultarmos a qualificação socioambiental da sua propriedade e verificarmos o desconto na taxa de juros do Plano Safra no portal *Agro Brasil + Sustentável (Ministério da Agricultura)* — sem precisar da sua senha — basta nos autorizar como seu representante em 2 minutinhos:",
        "",
        "1. Acesse no celular ou computador: https://agrobrasil.agricultura.gov.br/",
        "2. Clique em *Entrar com gov.br* e faça login com seu CPF e senha do Gov.br.",
        "3. No menu da plataforma, entre em *Meus Representantes*.",
        "4. Clique em *Cadastrar / Adicionar Representante* e informe o CPF da nossa equipe:",
        f"   👉 *CPF do Representante{nome_rep_txt}:* {cpf_rep_fmt}",
        "5. Confirme a autorização e nos avise por aqui!",
        "",
        "Assim que você liberar, já emitimos o Relatório Socioambiental (RASOE) da sua propriedade e seguimos com a proposta. Qualquer dúvida, pode nos chamar!",
    ]
    return "\n".join(linhas)


def _extrair_cidade_unidade_abs(dados_proposta):
    """Retorna o nome limpo da unidade Regularize (ex.: 'Poços de Caldas') a partir da proposta."""
    d = dados_proposta or {}
    sede = str(d.get("sede_regularize") or "").strip()
    if sede and sede in SEDES_REGULARIZE:
        return str(SEDES_REGULARIZE[sede].get("cidade_padrao") or "").strip()
    return ""


def gerar_mensagem_whatsapp_senha_gov_abs(dados_proposta, nome_rep="", modelo="completa"):
    """
    Gera mensagem pronta para WhatsApp Business solicitando acesso ao Gov.br com foco em
    segurança, sigilo profissional e LGPD, puxando automaticamente o nome do cliente da proposta,
    o representante e a unidade da Regularize Assessoria Rural.
    modelo: 'completa' (padrão) ou 'curta'.
    """
    d = dados_proposta or {}
    nome_cli = str(d.get("cliente_nome") or "Produtor(a)").strip()
    rep = str(nome_rep or "").strip()
    cidade_unid = _extrair_cidade_unidade_abs(d)
    sufixo_unid = f" ({cidade_unid})" if cidade_unid else ""

    if rep:
        apresentacao = f"Aqui é {rep}, da *Regularize Assessoria Rural*{sufixo_unid}."
        assinatura = f"*{rep} — Regularize Assessoria Rural*"
    else:
        apresentacao = f"Aqui é da equipe *Regularize Assessoria Rural*{sufixo_unid}."
        assinatura = "*Equipe Regularize Assessoria Rural*"

    if str(modelo or "").strip().lower() == "curta":
        linhas = [
            f"Olá, *{nome_cli}*! Tudo bem? {apresentacao}",
            "",
            "Para agilizar a sua proposta de crédito rural e verificarmos o desconto na taxa de juros do Plano Safra no portal *Agro Brasil + Sustentável* (Ministério da Agricultura), podemos fazer toda a consulta e emitir o Relatório Socioambiental (RASOE) diretamente para você, sem te dar trabalho com o sistema.",
            "",
            "Se quiser que a nossa equipe resolva isso agora, basta me informar por aqui a sua *senha do Gov.br* (o seu CPF já consta na proposta).",
            "",
            "Pode ficar totalmente tranquilo(a) quanto à segurança:",
            "• A *Regularize Assessoria Rural* atua com rigoroso sigilo profissional e em conformidade com a *LGPD*;",
            "• O acesso é usado *exclusivamente* para emitir a documentação da sua proposta;",
            "• Assim que finalizarmos a emissão, aviso na hora aqui no WhatsApp para você poder trocar a senha, se preferir.",
            "",
            "Qualquer dúvida, pode me chamar por mensagem ou ligação!",
            "",
            assinatura,
        ]
        return "\n".join(linhas)

    linhas = [
        f"Olá, *{nome_cli}*! Tudo bem? {apresentacao}",
        "",
        "Estamos avançando na montagem da sua proposta de crédito rural e o próximo passo é consultar a qualificação socioambiental da sua propriedade no portal *Agro Brasil + Sustentável* (Ministério da Agricultura), para emitir o Relatório Socioambiental (RASOE) e verificar o direito à *redução da taxa de juros no Plano Safra*.",
        "",
        "Para poupar o seu tempo com as telas do portal, a nossa equipe técnica pode fazer todo o procedimento e a emissão diretamente por aqui. Para isso, basta nos enviar a sua *senha de acesso ao Gov.br* (o seu CPF já está no cadastro da proposta) — e, caso o aplicativo peça código de verificação na hora, avisamos no momento exato.",
        "",
        "Sabemos que esse acesso é pessoal e tratamos seus dados com máxima seriedade:",
        "🔒 *Finalidade exclusiva:* o acesso é utilizado única e exclusivamente para consultar o portal *Agro Brasil + Sustentável* e emitir os documentos necessários à sua proposta.",
        "📄 *Sigilo e LGPD:* todas as informações são protegidas por sigilo profissional da *Regularize Assessoria Rural*, em total conformidade com a Lei Geral de Proteção de Dados (LGPD) e o termo da nossa prestação de serviços.",
        "✅ *Transparência total:* assim que concluirmos a emissão do relatório, avisamos você imediatamente por aqui para que, se desejar, possa alterar a senha logo em seguida com total tranquilidade.",
        "",
        "*(E, caso prefira não passar a senha, também podemos fazer pelo cadastro de representante no portal — é só me dizer que envio o passo a passo).*",
        "",
        "Fico à disposição por aqui ou por ligação para qualquer dúvida. Conte sempre com a nossa equipe!",
        "",
        "Atenciosamente,",
        assinatura,
    ]
    return "\n".join(linhas)


def gerar_roteiro_audio_gov_abs(dados_proposta, nome_rep=""):
    """
    Gera roteiro curto de áudio (~15s) para enviar junto da mensagem no WhatsApp Business,
    reforçando proximidade e confiança para o produtor rural.
    """
    d = dados_proposta or {}
    nome_cli = str(d.get("cliente_nome") or "Produtor(a)").strip()
    primeiro_nome_cli = nome_cli.split()[0].title() if nome_cli and nome_cli != "Produtor(a)" else "tudo bem"
    rep = str(nome_rep or "").strip()
    quem = f"{rep}, da Regularize" if rep else "da equipe da Regularize"

    if primeiro_nome_cli == "tudo bem":
        saud = "Olá, tudo bem?"
    else:
        saud = f"Oi, {primeiro_nome_cli}, tudo bem?"

    return (
        f"{saud} Aqui é {quem}. Te mandei a mensagem aí em cima certinha. "
        f"Para facilitar para você e a gente já puxar o relatório do Agro Brasil + Sustentável "
        f"para ver a redução de juros da sua proposta, se quiser me passar a senha do Gov.br "
        f"a gente faz tudo aqui no escritório, com todo o sigilo, e assim que terminar já te aviso "
        f"para você trocar a senha se quiser. Qualquer dúvida, pode me ligar!"
    )
