"""Coleta convenios e contratos de repasse (Portal da Transparencia/CGU) dos 417 municipios da Bahia.

Le a chave de scripts/.chave_portal_transparencia (nunca imprimir nem publicar a chave).
A API ignora filtros de data, entao pagina tudo por municipio e filtra aqui.
Mantem os instrumentos com vigencia terminando a partir de 2024 ou iniciados a partir de 2021.

Saida: saida/painel/cgu_convenios_ba.csv (retoma de onde parou se interrompido).
Limite do portal: 90 requisicoes por minuto de 6h as 24h; usamos ~1 a cada 0,8 s.
"""
import csv
import os
import sys
import time
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parent.parent
_ARQ = Path(__file__).resolve().parent / ".chave_portal_transparencia"
CHAVE = (os.environ.get("CGU_CHAVE") or (_ARQ.read_text() if _ARQ.exists() else "")).strip()
if not CHAVE:
    raise SystemExit("Chave da CGU ausente: defina CGU_CHAVE ou crie scripts/.chave_portal_transparencia")
URL = "https://api.portaldatransparencia.gov.br/api-de-dados/convenios"
H = {"chave-api-dados": CHAVE, "Accept": "application/json", "User-Agent": "senge-dados-publicos/1.0"}
SAIDA = RAIZ / "saida" / "painel" / "cgu_convenios_ba.csv"
FEITOS = RAIZ / "saida" / "painel" / "cgu_convenios_ba_feitos.txt"
CAMPOS = ["cod_ibge", "id", "numero", "situacao", "objeto", "valor", "valor_liberado", "contrapartida",
          "inicio_vigencia", "fim_vigencia", "orgao", "orgao_superior", "instrumento", "convenente",
          "convenente_tipo", "subfuncao"]


def get(params):
    for i in range(6):
        try:
            r = requests.get(URL, params=params, headers=H, timeout=60)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                time.sleep(30)
            else:
                print(f"  HTTP {r.status_code} {params}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"  {type(e).__name__} {params}", flush=True)
        time.sleep(4 * (i + 1))
    raise RuntimeError(f"falhou {params}")


def recente(c):
    ini = c.get("dataInicioVigencia") or ""
    fim = c.get("dataFinalVigencia") or ""
    return ini >= "2021-01-01" or fim >= "2024-01-01"


def main():
    municipios = []
    with open(RAIZ / "saida" / "municipios_ba.csv", encoding="utf-8-sig") as f:
        for linha in csv.DictReader(f, delimiter=";"):
            municipios.append(linha["cod_ibge"])
    feitos = set(FEITOS.read_text().split()) if FEITOS.exists() else set()
    novo = not SAIDA.exists()
    with open(SAIDA, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS, delimiter=";")
        if novo:
            w.writeheader()
        for n, cod in enumerate(municipios, 1):
            if cod in feitos:
                continue
            pagina, total = 1, 0
            while True:
                dados = get({"codigoIBGE": cod, "pagina": pagina})
                if not dados:
                    break
                for c in dados:
                    if not recente(c):
                        continue
                    conv = c.get("convenente") or {}
                    org = c.get("orgao") or {}
                    sub = c.get("subfuncao") or {}
                    w.writerow({
                        "cod_ibge": cod, "id": c.get("id"),
                        "numero": (c.get("dimConvenio") or {}).get("numero"),
                        "situacao": c.get("situacao"),
                        "objeto": ((c.get("dimConvenio") or {}).get("objeto") or "").replace("\n", " ").strip()[:300],
                        "valor": c.get("valor"), "valor_liberado": c.get("valorLiberado"),
                        "contrapartida": c.get("valorContrapartida"),
                        "inicio_vigencia": c.get("dataInicioVigencia"), "fim_vigencia": c.get("dataFinalVigencia"),
                        "orgao": org.get("sigla") or org.get("nome"),
                        "orgao_superior": (org.get("orgaoMaximo") or {}).get("sigla"),
                        "instrumento": (c.get("tipoInstrumento") or {}).get("descricao"),
                        "convenente": conv.get("nome"), "convenente_tipo": conv.get("tipo"),
                        "subfuncao": (sub.get("descricaoSubfuncap") or "").strip(),
                    })
                    total += 1
                if len(dados) < 15:
                    break
                pagina += 1
                time.sleep(0.8)
            f.flush()
            with open(FEITOS, "a") as g:
                g.write(cod + "\n")
            print(f"[{n}/{len(municipios)}] {cod}: {total} instrumentos recentes, {pagina} pagina(s)", flush=True)
            time.sleep(0.8)
    print("OK", flush=True)


if __name__ == "__main__":
    sys.exit(main())
