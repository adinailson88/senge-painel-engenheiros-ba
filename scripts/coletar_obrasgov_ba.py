"""Coleta as obras federais da Bahia no Obrasgov (API publica, sem chave).

Saidas em saida/painel/:
  obrasgov_projetos_ba.csv   um projeto por linha (situacao, valor previsto, tomador, executor)
  obrasgov_municipios_ba.csv projeto x municipio (cod_ibge), a partir de /geometria
  obrasgov_paralisadas_ba.csv motivo informado nas obras paralisadas/canceladas

Uso: python scripts/coletar_obrasgov_ba.py
"""
import csv
import sys
import time
from pathlib import Path

import requests

BASE = "https://api-publica.obrasgov.gestao.gov.br/obras"
H = {"User-Agent": "senge-dados-publicos/1.0", "Accept": "application/json"}
SAIDA = Path(__file__).resolve().parent.parent / "saida" / "painel"
SAIDA.mkdir(parents=True, exist_ok=True)


def get(path, params, tentativas=6):
    for i in range(tentativas):
        try:
            r = requests.get(BASE + path, params=params, headers=H, timeout=90)
            if r.status_code == 200:
                return r.json()
            print(f"  {path} {params.get('pagina')} -> HTTP {r.status_code}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  {path} {params.get('pagina')} -> {type(e).__name__}", flush=True)
        time.sleep(3 * (i + 1))
    raise RuntimeError(f"falhou: {path} {params}")


def paginar(path, filtro, tam=100):
    pagina = 1
    while True:
        j = get(path, {**filtro, "pagina": pagina, "tamanho_da_pagina": tam})
        dados = j.get("data") or []
        for d in dados:
            yield d
        total = j.get("total_pages") or 1
        if pagina % 10 == 0 or pagina == total:
            print(f"{path}: pagina {pagina}/{total}", flush=True)
        if pagina >= total or not dados:
            break
        pagina += 1
        time.sleep(0.2)


def nomes(lista, chave):
    return " | ".join(sorted({(x.get(chave) or "").strip() for x in (lista or []) if x.get(chave)}))


def main():
    # 1) projetos da BA
    projetos = {}
    for p in paginar("/projeto-investimento", {"uf_principal": "BA"}):
        previsto = sum((i.get("vl_investimento_previsto") or 0) for i in p.get("investimentos_previstos") or [])
        projetos[p["id_projeto_investimento"]] = {
            "id_projeto": p["id_projeto_investimento"],
            "nome": (p.get("desc_nome") or "").strip(),
            "descricao": (p.get("desc_projeto") or "").strip().replace("\n", " ")[:300],
            "natureza": p.get("natureza_intervencao"),
            "especie": p.get("especie_intervencao"),
            "situacao": p.get("situacao"),
            "dt_inicial_prevista": p.get("dt_inicial_prevista"),
            "dt_final_prevista": p.get("dt_final_prevista"),
            "dt_final_efetiva": p.get("dt_final_efetiva"),
            "valor_previsto": round(previsto, 2),
            "organizacao_resp": (p.get("organizacao_resp") or "").strip(),
            "tomador": nomes(p.get("tomadores"), "organizacao_tomador"),
            "executor": nomes(p.get("executores"), "organizacao_executor"),
            "repassador": nomes(p.get("repassadores"), "organizacao_repassador"),
        }
    print(f"{len(projetos)} projetos", flush=True)
    campos = list(next(iter(projetos.values())).keys())
    with open(SAIDA / "obrasgov_projetos_ba.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos, delimiter=";")
        w.writeheader()
        w.writerows(projetos.values())

    # 2) projeto x municipio
    pares = set()
    for g in paginar("/geometria", {"sg_uf": "BA"}):
        if g.get("cod_ibge"):
            pares.add((g["id_projeto_investimento"], str(g["cod_ibge"]), g.get("no_municipio") or ""))
    with open(SAIDA / "obrasgov_municipios_ba.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["id_projeto", "cod_ibge", "municipio"])
        w.writerows(sorted(pares))
    print(f"{len(pares)} pares projeto-municipio", flush=True)

    # 3) motivos de paralisacao/cancelamento, so dos projetos da BA
    ids = set(projetos)
    ultimo = {}
    for h in paginar("/historico-situacao-cancelada-paralisada", {}):
        i = h.get("id_projeto_investimento")
        if i in ids:
            d = h.get("data_historico_situacao_investimento") or ""
            if i not in ultimo or d >= ultimo[i]["data"]:
                ultimo[i] = {
                    "id_projeto": i,
                    "situacao_historico": h.get("descricao_historico_situacao_investimento"),
                    "data": d,
                    "justificativa": (h.get("justificativa_cancelada_paralisada") or "").strip().replace("\n", " ")[:400],
                }
    with open(SAIDA / "obrasgov_paralisadas_ba.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id_projeto", "situacao_historico", "data", "justificativa"], delimiter=";")
        w.writeheader()
        w.writerows(ultimo.values())
    print(f"{len(ultimo)} projetos com motivo de paralisacao/cancelamento", flush=True)
    print("OK", flush=True)


if __name__ == "__main__":
    sys.exit(main())
