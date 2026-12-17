"""Monta os arquivos do painel v2 (Senge Bahia) em saida/painel/.

Entradas (todas ja coletadas, sem rede):
  saida/municipios_ba.csv, base_municipal.csv, siconfi_dca_obras_5anos.csv, quadro_engenheiros.csv
  saida/painel/fonte_rais2025_engenharia.txt, fonte_rais2025_outros_nivel_superior.txt,
  fonte_rais_serie_2021_2025.txt, fonte_cbo_engenharia.txt, territorios_identidade_ba.csv
  saida/painel/obrasgov_*.csv (scripts/coletar_obrasgov_ba.py) e cgu_convenios_ba.csv (scripts/coletar_convenios_cgu_ba.py)

Saidas: painel_municipios.csv, painel_vinculos.csv, painel_remuneracao.csv, painel_serie.csv,
        painel_obras_federais.csv, painel_referencias.csv, painel_saneamento.csv, painel_empresas_publicas.csv

Regras: ver saida/_apoio_investigacao/ESPEC_painel_v2.md (secao 4). O script PARA com erro se uma conferencia falhar.
"""
import csv
import re
import sys
from datetime import date
from collections import defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "saida"
P = SAIDA / "painel"
HOJE = date.today().isoformat()
PORTES = ["até 20 mil", "20 a 50 mil", "50 a 100 mil", "100 a 500 mil", "acima de 500 mil"]
CAT = {"E": "Estatutário efetivo", "C": "Celetista", "M": "Comissionado", "T": "Temporário ou contrato"}
ORG = {"P": "Prefeitura", "A": "Autarquia ou fundação"}
FATOR_13_33 = 13.33
TIPO_PREST = {"Administracao publica direta": "Prefeitura (administração direta)", "Autarquia": "Autarquia (SAAE e similares)",
              "Empresa publica": "Empresa pública", "Sociedade de economia mista com administracao publica": "Sociedade de economia mista",
              "Empresa privada": "Empresa privada (concessão)"}
NAT_EMP = {"2011": "Empresa pública", "2038": "Sociedade de economia mista"}
CNAE_DIV = {"06": "Extração de petróleo e gás natural", "07": "Extração de minerais metálicos", "20": "Fabricação de produtos químicos",
            "35": "Eletricidade, gás e outras utilidades", "36": "Captação, tratamento e distribuição de água", "42": "Obras de infraestrutura",
            "52": "Armazenamento e atividades auxiliares dos transportes", "53": "Correio e outros serviços de entrega",
            "62": "Tecnologia da informação", "64": "Serviços financeiros", "72": "Pesquisa e desenvolvimento científico",
            "84": "Administração pública, defesa e seguridade social"}
# Salario minimo por ano de referencia do dado (Lei 4.950-A: 6 SM para 6h; 8,5 SM para 8h)
SM = {2025: 1518.0, 2026: 1621.0}
SM_STF = 1212.0  # fev/2022, base congelada pelas ADPFs 53, 149 e 171
LIMITES_LRF = (48.6, 51.3, 54.0)  # alerta, prudencial, limite


def ler_csv(caminho, sep=";"):
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=sep))


def num(v):
    if v is None:
        return None
    v = str(v).strip()
    if v in ("", "ND", "nan", "None"):
        return None
    try:
        return float(v.replace(",", ".")) if v.count(",") == 1 and "." not in v else float(v)
    except ValueError:
        return None


def mediana_ponderada(pares):
    """pares = [(valor, peso)]"""
    pares = sorted((v, w) for v, w in pares if v is not None and w and w > 0)
    if not pares:
        return None
    total = sum(w for _, w in pares)
    acc = 0
    for v, w in pares:
        acc += w
        if acc >= total / 2:
            return v
    return pares[-1][0]


def fmt(v, casas=2):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.{casas}f}".rstrip("0").rstrip(".") if casas else str(int(round(v)))
    return str(v)


def piso(horas, ano, stf=False):
    sm = SM_STF if stf else SM[ano]
    if horas <= 36:
        return round(6 * sm * (horas / 30 if horas < 30 else 1), 2)
    return round(8.5 * sm, 2)


def gravar(nome, campos, linhas):
    with open(P / nome, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";", extrasaction="ignore")
        w.writeheader()
        for l in linhas:
            w.writerow({k: fmt(v) if not isinstance(v, str) else v for k, v in l.items()})
    print(f"  {nome}: {len(linhas)} linhas")


def main():
    erros = []

    # ---------- base dos municipios ----------
    mun = {r["cod_ibge"]: r for r in ler_csv(SAIDA / "municipios_ba.csv")}
    fiscal = {r["cod_ibge"]: r for r in ler_csv(SAIDA / "base_municipal.csv")}
    terr = {r["cod_ibge"]: r["territorio_identidade"] for r in ler_csv(P / "territorios_identidade_ba.csv")}
    if len(mun) != 417:
        erros.append(f"municipios_ba.csv tem {len(mun)} linhas (esperado 417)")
    if len(terr) != 417:
        erros.append(f"territorios tem {len(terr)} linhas (esperado 417)")
    cbo = {r["cbo"]: r["modalidade"] for r in ler_csv(P / "fonte_cbo_engenharia.txt", "|")}

    # ---------- DCA 5 anos ----------
    dca = defaultdict(list)
    for r in ler_csv(SAIDA / "siconfi_dca_obras_5anos.csv"):
        v = num(r["obras_empenhadas"])
        if r.get("enviou_dca", "").lower().startswith("s") and v is not None:
            dca[r["cod_ibge"]].append(v)

    # ---------- quadro de engenheiros: RAIS 2025 ----------
    vinc = []  # dicts
    for r in ler_csv(P / "fonte_rais2025_engenharia.txt", "|"):
        h = num(r["horas"])
        vinc.append({
            "cod_ibge": r["cod_ibge"], "modalidade": cbo[r["cbo"]], "cat": r["cat"], "n": int(r["n"]),
            "rem_total": num(r["rem_mediana"]), "salario_base": None, "horas": h,
            "orgao": ORG[r["org"]], "fonte": "RAIS 2025 (Base dos Dados), administração municipal",
            "ano_ref": 2025,
        })

    # ---------- camada de portal, lei e edital (prevalece sobre a RAIS na categoria que cobre) ----------
    portal = []
    refs_portal = defaultdict(list)  # outros cargos de nivel superior levantados no portal do proprio municipio
    for r in ler_csv(SAIDA / "quadro_engenheiros.csv"):
        if "RAIS" in (r.get("fonte") or ""):
            continue
        cv = (r.get("categoria_vinculo") or "").lower()
        if cv.startswith("refer"):
            b = num(r["salario_base_rs"])
            if b is not None:
                refs_portal[r["cod_ibge"]].append((b, int(float(r["quantidade_vinculos"]))))
            continue
        cat = "E" if "estat" in cv else "C" if "clt" in cv else "M" if "comission" in cv else "T"
        cargo = r["cargo"].strip()
        if cargo.lower().startswith("analista de planejamento"):
            modal = "Analista de infraestrutura e obras (cargo genérico)"
        elif cargo.lower().startswith("cargos comissionados"):
            modal = "Chefia em engenharia (formação não confirmada)"
        else:
            modal = re.sub(r"\s+REDA$", "", cargo)
        fonte = (r.get("fonte") or "").split(";")[0].split(".")[0][:160]
        portal.append({
            "cod_ibge": r["cod_ibge"], "modalidade": modal, "cat": cat, "n": int(float(r["quantidade_vinculos"])),
            "rem_total": None, "salario_base": num(r["salario_base_rs"]), "horas": num(r["jornada_semanal_horas"]),
            "orgao": "Prefeitura", "fonte": "Portal/lei/edital: " + fonte, "ano_ref": 2026,
        })
    coberto = {(p["cod_ibge"], p["cat"]) for p in portal}
    vinc = [v for v in vinc if (v["cod_ibge"], v["cat"]) not in coberto] + portal

    for v in vinc:
        if v["cod_ibge"] not in mun:
            erros.append(f"codigo IBGE desconhecido no quadro: {v['cod_ibge']}")

    # ---------- agregados por municipio ----------
    por_mun = defaultdict(list)
    for v in vinc:
        por_mun[v["cod_ibge"]].append(v)
    pop = {c: num(m["populacao"]) for c, m in mun.items()}
    porte = {c: m["porte"] for c, m in mun.items()}

    # medianas de referencia
    outros = {r["cod_ibge"]: (int(r["n_vinculos"]), float(r["mediana_rem"]))
              for r in ler_csv(P / "fonte_rais2025_outros_nivel_superior.txt", "|")}
    for c, pares in refs_portal.items():  # o portal do proprio municipio prevalece sobre a RAIS
        outros[c] = (sum(w for _, w in pares), mediana_ponderada(pares))
    por_porte = defaultdict(list)
    for v in vinc:
        if v["cat"] in ("E", "C") and v["rem_total"]:
            por_porte[porte[v["cod_ibge"]]].append((v["rem_total"], v["n"]))
    med_porte = {p: mediana_ponderada(l) for p, l in por_porte.items()}

    # ---------- remuneracao por linha ----------
    rem_linhas = []
    for v in vinc:
        c = v["cod_ibge"]
        horas = v["horas"]
        assumida = False
        if horas is None or horas < 10:
            horas, assumida = 40.0, True
        base = v["salario_base"]
        total = v["rem_total"]
        pg = piso(horas, v["ano_ref"])
        ps = piso(horas, v["ano_ref"], stf=True)
        med_out = outros.get(c, (0, None))[1]
        med_p = med_porte.get(porte[c])
        comparado = base if base is not None else total
        tipo_comp = "salário-base" if base is not None else ("remuneração total RAIS" if total is not None else "")
        if v["cat"] in ("M", "T"):
            classe, custo, custo_tipo = "Não se aplica (vínculo precário)", None, ""
        elif comparado is None:
            classe, custo, custo_tipo = "Sem remuneração informada", None, ""
        else:
            refs = [m for m in (med_out, med_p) if m is not None]
            if base is not None:
                if base >= pg:
                    classe = "Adequada"
                elif refs and base >= max(refs):
                    classe = "Parcialmente adequada"
                else:
                    classe = "Inadequada"
            else:
                classe = ("Indeterminada (salário-base não levantado)" if total >= pg
                          else "Abaixo do piso (remuneração total)")
            if comparado < pg:
                custo = round((pg - comparado) * v["n"] * FATOR_13_33, 2)
                custo_tipo = "salário-base" if base is not None else "mínimo estimado (remuneração total)"
            else:
                custo, custo_tipo = 0.0, ""
        rem_linhas.append({
            "cod_ibge": c, "municipio": mun[c]["municipio"], "territorio": terr.get(c, ""), "porte": porte[c],
            "modalidade": v["modalidade"], "categoria": CAT[v["cat"]], "orgao": v["orgao"], "vinculos": v["n"],
            "jornada_horas": horas, "jornada_assumida_40h": "sim" if assumida else "",
            "salario_base_rs": base, "remuneracao_total_rais_rs": total, "base_da_comparacao": tipo_comp,
            "ano_referencia": v["ano_ref"], "piso_lei_4950a_rs": pg, "base_stf_rs": ps,
            "mediana_outros_nivel_superior_rs": med_out, "mediana_engenheiros_mesmo_porte_rs": med_p,
            "classificacao": classe, "custo_anual_sem_encargos_rs": custo, "custo_tipo": custo_tipo,
            "fonte": v["fonte"],
        })

    # ---------- obras federais (Obrasgov) ----------
    og_proj, og_mun, og_par = {}, defaultdict(set), {}
    if (P / "obrasgov_projetos_ba.csv").exists() and (P / "obrasgov_municipios_ba.csv").exists():
        og_proj = {r["id_projeto"]: r for r in ler_csv(P / "obrasgov_projetos_ba.csv")}
        for r in ler_csv(P / "obrasgov_municipios_ba.csv"):
            og_mun[r["cod_ibge"]].add(r["id_projeto"])
        if (P / "obrasgov_paralisadas_ba.csv").exists():
            og_par = {r["id_projeto"]: r for r in ler_csv(P / "obrasgov_paralisadas_ba.csv")}
    else:
        print("  AVISO: Obrasgov ainda nao coletado; colunas ficam vazias")
    municipal = re.compile(r"MUNIC[IÍ]P|PREFEITURA|^PMS", re.I)

    def sit(p):
        s = (p.get("situacao") or "").lower()
        return ("paralisada" if "paralis" in s else "inacabada" if "inacab" in s else "execucao" if "execu" in s else
                "concluida" if "conclu" in s else "cancelada" if "cancel" in s else "cadastrada" if "cadastr" in s else "outra")

    # ---------- convenios CGU ----------
    cgu = defaultdict(lambda: {"n": 0, "valor": 0.0, "obras": 0})
    obra_kw = re.compile(r"OBRA|CONSTRU|REFORMA|AMPLIA|PAVIMENT|DRENAGEM|SANEAMENTO|ESGOTO|ABASTECIMENTO|QUADRA|PONTE|ESCOLA|CRECHE|UNIDADE BASICA|PRACA|URBANIZA|INFRAESTRUTURA", re.I)
    cgu_ok = (P / "cgu_convenios_ba.csv").exists()
    if cgu_ok:
        for r in ler_csv(P / "cgu_convenios_ba.csv"):
            if "municipal" not in (r.get("convenente_tipo") or "").lower():
                continue
            if (r.get("fim_vigencia") or "") < HOJE:
                continue
            g = cgu[r["cod_ibge"]]
            g["n"] += 1
            g["valor"] += num(r["valor"]) or 0.0
            if obra_kw.search(r.get("objeto") or ""):
                g["obras"] += 1
    else:
        print("  AVISO: convenios CGU ainda nao coletados; colunas ficam vazias")

    # ---------- saneamento (SNIS 2022) e empresas publicas (RAIS 2025) ----------
    snis = ler_csv(P / "fonte_snis_2022_prestadores_ba.txt", "|")
    snis_mun = defaultdict(list)
    for r in snis:
        if r["cod_ibge"] not in mun:
            erros.append(f"SNIS: codigo {r['cod_ibge']} fora dos 417 municipios")
        r["tipo"] = TIPO_PREST[r["natureza"]]
        snis_mun[r["cod_ibge"]].append(r)
    emp_src = ler_csv(P / "fonte_rais2025_empresas_publicas_engenharia.txt", "|")

    def efet_mun(c):
        return sum(v["n"] for v in por_mun.get(c, []) if v["cat"] in ("E", "C"))

    def soma_snis(c, k):
        vs = [num(r[k]) for r in snis_mun.get(c, []) if num(r[k]) is not None]
        return round(sum(vs), 2) if vs else None

    def principal(c):
        rs = snis_mun.get(c, [])
        return max(rs, key=lambda r: num(r["empregados"]) or 0) if rs else None

    # ---------- painel_municipios ----------
    rem_por_mun = defaultdict(list)
    for l in rem_linhas:
        rem_por_mun[l["cod_ibge"]].append(l)
    mun_linhas = []
    for c, m in mun.items():
        vs = por_mun.get(c, [])
        n = {k: sum(v["n"] for v in vs if v["cat"] == k) for k in "ECMT"}
        total = sum(n.values())
        efet = n["E"] + n["C"]
        situ = ("Nenhum identificado" if total == 0 else "Só precários" if efet == 0 else "Com efetivo ou celetista")
        modal = sorted({v["modalidade"] for v in vs if "formação não confirmada" not in v["modalidade"]})
        fontes = sorted({("Portal/lei/edital" if v["fonte"].startswith("Portal") else "RAIS 2025") for v in vs})
        f = fiscal.get(c, {})
        dtp = num(f.get("dtp_pct_rcl"))
        faixa = ("" if dtp is None else "Dado a conferir (acima de 100%)" if dtp > 100 else
                 "Acima do limite (54%)" if dtp > LIMITES_LRF[2] else
                 "Prudencial (51,3% a 54%)" if dtp > LIMITES_LRF[1] else
                 "Alerta (48,6% a 51,3%)" if dtp > LIMITES_LRF[0] else "Abaixo do alerta (até 48,6%)")
        anos = dca.get(c, [])
        media5 = sum(anos) / len(anos) if anos else None
        rem_ef = mediana_ponderada([(v["rem_total"], v["n"]) for v in vs if v["cat"] == "E"])
        rem_pr = mediana_ponderada([(v["rem_total"], v["n"]) for v in vs if v["cat"] in ("M", "T")])
        custos = [l["custo_anual_sem_encargos_rs"] for l in rem_por_mun.get(c, []) if l["custo_anual_sem_encargos_rs"]]
        custo = round(sum(custos), 2) if custos else (0.0 if rem_por_mun.get(c) else None)
        rcl, margem = num(f.get("rcl")), num(f.get("margem_ate_prudencial"))
        ids = og_mun.get(c, set())
        pref = [og_proj[i] for i in ids if i in og_proj and municipal.search((og_proj[i].get("tomador", "") + " " + og_proj[i].get("executor", "")))]
        g = cgu.get(c, {"n": 0, "valor": 0.0, "obras": 0})
        mun_linhas.append({
            "cod_ibge": c, "municipio": m["municipio"], "territorio": terr.get(c, ""), "porte": porte[c],
            "populacao": pop[c], "efetivos": n["E"], "celetistas": n["C"], "comissionados": n["M"], "temporarios": n["T"],
            "total_engenheiros": total, "pct_precario": round((n["M"] + n["T"]) / total * 100, 1) if total else None,
            "situacao_quadro": situ, "efetivos_por_10mil_hab": round(efet / pop[c] * 10000, 2) if pop[c] else None,
            "modalidades": "; ".join(modal), "n_modalidades": len(modal), "fonte_quadro": " + ".join(fontes),
            "rem_mediana_efetivos_rais": rem_ef, "rem_mediana_precarios_rais": rem_pr,
            "outros_nivel_superior_mediana": outros.get(c, (None, None))[1], "outros_nivel_superior_n": outros.get(c, (None, None))[0],
            "rcl": rcl, "dtp_pct_rcl": dtp, "faixa_lrf": faixa, "margem_ate_prudencial": margem,
            "obras_2025": num(f.get("obras_empenhadas")), "obras_media_2021_2025": media5, "anos_dca": len(anos),
            "obras_por_habitante": round(media5 / pop[c], 2) if media5 is not None and pop[c] else None,
            "obras_por_efetivo": round(media5 / efet, 2) if media5 is not None and efet else None,
            "pncp_conc_eng": num(f.get("concorrencias_engenharia")), "pncp_valor_eng": num(f.get("valor_estimado_engenharia")),
            "transf_especiais_invest": num(f.get("transferencias_especiais_investimento_total")),
            "obrasgov_pref_total": len(pref) if og_proj else None,
            "obrasgov_pref_execucao": sum(sit(p) == "execucao" for p in pref) if og_proj else None,
            "obrasgov_pref_paralisadas": sum(sit(p) in ("paralisada", "inacabada") for p in pref) if og_proj else None,
            "obrasgov_pref_valor_previsto": round(sum(num(p["valor_previsto"]) or 0 for p in pref), 2) if og_proj else None,
            "cgu_vigentes_n": g["n"] if cgu_ok else None, "cgu_vigentes_valor": round(g["valor"], 2) if cgu_ok else None,
            "cgu_vigentes_obras_n": g["obras"] if cgu_ok else None,
            "saneamento_tipo": (principal(c) or {}).get("tipo"), "saneamento_prestador": (principal(c) or {}).get("prestador"),
            "saneamento_empregados": soma_snis(c, "empregados"), "saneamento_despesa_pessoal": soma_snis(c, "despesa_pessoal"),
            "saneamento_investimento": soma_snis(c, "investimento"),
            "custo_adequacao_sem_encargos": custo,
            "custo_pct_rcl": round(custo / rcl * 100, 3) if custo and rcl else (0.0 if custo == 0 else None),
            "custo_pct_margem": round(custo / margem * 100, 1) if custo and margem and margem > 0 else None,
        })

    # ---------- conferencias ----------
    if len(mun_linhas) != 417:
        erros.append("painel_municipios nao tem 417 linhas")
    for l in mun_linhas:
        if l["total_engenheiros"] != l["efetivos"] + l["celetistas"] + l["comissionados"] + l["temporarios"]:
            erros.append(f"soma das categorias diverge em {l['municipio']}")
    soma_vinc = sum(v["n"] for v in vinc)
    if soma_vinc != sum(l["total_engenheiros"] for l in mun_linhas):
        erros.append("total de vinculos diverge entre quadro e municipios")
    for l in rem_linhas:
        for k in ("salario_base_rs", "remuneracao_total_rais_rs", "custo_anual_sem_encargos_rs"):
            if l[k] is not None and l[k] < 0:
                erros.append(f"valor negativo em {l['municipio']} {k}")
    if len({l["cod_ibge"] for l in mun_linhas}) != 417:
        erros.append("codigos IBGE duplicados ou faltando em painel_municipios")
    # tabelas novas
    san_linhas = []
    for c in sorted(snis_mun):
        for r in snis_mun[c]:
            emp = num(r["empregados"])
            dp = num(r["despesa_pessoal"])
            san_linhas.append({
                "cod_ibge": c, "municipio": mun[c]["municipio"], "territorio": terr.get(c, ""), "porte": porte[c], "populacao": pop[c],
                "prestador": r["prestador"], "sigla": r["sigla"], "tipo_prestador": r["tipo"], "servico": r["servico"],
                "empregados": emp, "despesa_pessoal_rs": dp,
                "despesa_por_empregado_rs": round(dp / emp, 0) if dp and emp else None, "investimento_rs": num(r["investimento"]),
                "atendimento_agua_pct": num(r["atend_agua"]), "coleta_esgoto_pct": num(r["coleta_esgoto"]),
                "tratamento_esgoto_pct": num(r["trat_esgoto"]), "perdas_agua_pct": num(r["perda_agua"]),
                "receita_operacional_rs": num(r["receita_operacional"]), "engenheiros_efetivos_celetistas_municipio": efet_mun(c),
                "ano_ref": 2022,
            })
    emp_linhas = []
    for r in emp_src:
        c = r["cod_ibge"]
        if c not in mun:
            erros.append(f"empresas publicas: codigo {c} fora dos 417 municipios")
            continue
        nat = NAT_EMP[r["natureza"]]
        eh_municipal = r["cnae"] == "36" and any(x["tipo"] in ("Empresa pública", "Sociedade de economia mista") for x in snis_mun.get(c, []))
        h = num(r["horas"]) or 40.0
        rem = num(r["rem_mediana"])
        if r["cat"] in ("M", "T"):
            fr = "Não se aplica (vínculo precário)"
        elif rem is None:
            fr = "Sem remuneração informada"
        else:
            fr = "Alcança o piso com a remuneração total (salário-base não levantado)" if rem >= piso(h, 2025) else "Abaixo do piso (remuneração total)"
        emp_linhas.append({
            "cod_ibge": c, "municipio": mun[c]["municipio"], "territorio": terr.get(c, ""), "porte": porte[c],
            "natureza": nat, "ramo_atividade": CNAE_DIV.get(r["cnae"], "Divisão " + r["cnae"]), "modalidade": cbo[r["cbo"]],
            "categoria": CAT[r["cat"]], "vinculos": int(r["n"]), "remuneracao_total_rais_rs": rem, "jornada_horas": h,
            "frente_ao_piso": fr,
            "esfera": "Municipal (confirmada pelo SNIS)" if eh_municipal else "Não identificada (municipal, estadual ou federal)",
        })
    if sum(l["vinculos"] for l in emp_linhas) != sum(int(r["n"]) for r in emp_src):
        erros.append("soma de vinculos de empresas publicas diverge da fonte")
    if any(l["empregados"] is not None and l["empregados"] < 0 for l in san_linhas):
        erros.append("empregados negativos no SNIS")
    if erros:
        print("FALHAS NAS CONFERENCIAS:")
        for e in erros[:30]:
            print(" -", e)
        sys.exit(1)

    # ---------- gravacao ----------
    gravar("painel_municipios.csv", list(mun_linhas[0].keys()), mun_linhas)
    gravar("painel_saneamento.csv", list(san_linhas[0].keys()), san_linhas)
    gravar("painel_empresas_publicas.csv", list(emp_linhas[0].keys()), emp_linhas)
    gravar("painel_remuneracao.csv", list(rem_linhas[0].keys()), rem_linhas)
    vinc_out = [{
        "cod_ibge": v["cod_ibge"], "municipio": mun[v["cod_ibge"]]["municipio"], "territorio": terr.get(v["cod_ibge"], ""),
        "porte": porte[v["cod_ibge"]], "modalidade": v["modalidade"], "categoria": CAT[v["cat"]], "orgao": v["orgao"],
        "vinculos": v["n"], "remuneracao_total_rais_rs": v["rem_total"], "salario_base_rs": v["salario_base"],
        "jornada_horas": v["horas"], "fonte": v["fonte"],
    } for v in sorted(vinc, key=lambda x: (x["cod_ibge"], x["modalidade"], x["cat"]))]
    gravar("painel_vinculos.csv", list(vinc_out[0].keys()), vinc_out)

    serie = [{"ano": r["ano"], "categoria": r["categoria"], "vinculos": r["vinculos"], "municipios": r["municipios"],
              "remuneracao_mediana_rs": r["rem_mediana"]} for r in ler_csv(P / "fonte_rais_serie_2021_2025.txt", "|")]
    gravar("painel_serie.csv", list(serie[0].keys()), serie)

    obras_fed = []
    for c, ids in og_mun.items():
        for i in ids:
            p = og_proj.get(i)
            if not p or not municipal.search(p.get("tomador", "") + " " + p.get("executor", "")):
                continue
            if sit(p) in ("paralisada", "inacabada", "cancelada", "execucao"):
                obras_fed.append({
                    "cod_ibge": c, "municipio": mun[c]["municipio"] if c in mun else "", "id_projeto": i, "nome": p["nome"],
                    "descricao": p["descricao"], "especie": p["especie"], "situacao": p["situacao"],
                    "valor_previsto_rs": num(p["valor_previsto"]), "tomador": p["tomador"], "executor": p["executor"],
                    "repassador": p["repassador"], "dt_final_prevista": p["dt_final_prevista"],
                    "motivo_informado": (og_par.get(i) or {}).get("justificativa", ""),
                    "data_situacao": (og_par.get(i) or {}).get("data", ""),
                })
    campos_og = ["cod_ibge", "municipio", "id_projeto", "nome", "descricao", "especie", "situacao", "valor_previsto_rs",
                 "tomador", "executor", "repassador", "dt_final_prevista", "motivo_informado", "data_situacao"]
    gravar("painel_obras_federais.csv", campos_og, obras_fed)

    caged = [("Mediana de salário de admissão de engenheiro no setor privado, BA, 2025 (Novo Caged)", 10302.0,
              "Base dos Dados br_me_caged.microdados_movimentacao; 2.707 admissões; quartis R$ 6.214 e R$ 12.903; jornada mediana 44h"),
             ("Mediana de salário de admissão de engenheiro no setor privado, BA, 2024 (Novo Caged)", 10500.0, "2.640 admissões; quartis R$ 5.500 e R$ 12.631"),
             ("Mediana de salário de admissão de engenheiro no setor privado, BA, 2023 (Novo Caged)", 7920.0, "2.219 admissões; quartis R$ 4.200 e R$ 11.220"),
             ("Mediana de salário de admissão de engenheiro no setor privado, BA, 2026 parcial (Novo Caged)", 10302.0, "794 admissões até o último mês publicado; quartis R$ 4.611 e R$ 13.601"),
             ("Salário mínimo 2025", 1518.0, "Decreto federal"), ("Salário mínimo 2026", 1621.0, "Decreto federal"),
             ("Piso Lei 4.950-A, 6h, 2025", piso(30, 2025), "6 SM"), ("Piso Lei 4.950-A, 8h, 2025", piso(40, 2025), "8,5 SM"),
             ("Piso Lei 4.950-A, 6h, 2026", piso(30, 2026), "6 SM"), ("Piso Lei 4.950-A, 8h, 2026", piso(40, 2026), "8,5 SM"),
             ("Base STF, 6h", piso(30, 2025, True), "ADPFs 53, 149 e 171; SM de fev/2022 = R$ 1.212"),
             ("Base STF, 8h", piso(40, 2025, True), "ADPFs 53, 149 e 171"),
             ("Fator 13,33", FATOR_13_33, "12 salários + 13º + 1/3 de férias"),
             ("Encargos patronais", "", "Não incluídos: parâmetro a definir pela diretoria")]
    gravar("painel_referencias.csv", ["referencia", "valor", "fonte_ou_nota"],
           [{"referencia": a, "valor": b, "fonte_ou_nota": c} for a, b, c in caged])
    print("OK: conferencias passaram.")


if __name__ == "__main__":
    main()
