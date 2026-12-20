"""Arquiva apenas resultados disponíveis na API já usada pelo portal."""
import argparse
import html
import json
import re
import urllib.request
from collections import defaultdict
from datetime import datetime, date
from pathlib import Path
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

BASE = "https://superbancas.app"
API = "https://script.google.com/macros/s/AKfycbyQpGrbaq8q8xUB6n2qT6tabyg7cJ6zdw3l1V5yb1ftKWy2Hl8s1YdCsYZ0ARu_kk4KHg/exec?action=resultados"
ROOT = Path("resultados-lotto-trivo")
STATE = ROOT / "arquivo.json"
TZ = ZoneInfo("America/Sao_Paulo")
HOURS = (1,5,7,9,11,13,15,18,20,22)
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"

def get_rows(data):
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if not isinstance(data, dict):
        return []
    for key in ("resultados","results","data","dados","concursos","draws","items"):
        if key in data:
            rows = get_rows(data[key])
            if rows:
                return rows
    return max((get_rows(v) for v in data.values() if isinstance(v, list)), key=len, default=[])

def source_time(row):
    stamp = str(row.get("datetime") or "").strip()
    if stamp:
        try:
            dt = datetime.fromisoformat(stamp.replace("Z","+00:00"))
            if "T" in stamp or " " in stamp:
                return dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt.astimezone(TZ)
        except ValueError:
            pass
    sid = str(row.get("id") or "").strip()
    if re.fullmatch(r"\d{14}", sid):
        try:
            return datetime.strptime(sid,"%Y%m%d%H%M%S").replace(tzinfo=TZ)
        except ValueError:
            return None
    d = next((str(row[k]).strip() for k in row if k.lower() in ("data","date","dia") and row[k]),"")
    t = next((str(row[k]).strip() for k in row if k.lower() in ("horario","time","hora") and row[k]),"")
    # Rejeita datas seriais de planilha no campo hora.
    if not re.fullmatch(r"\d{1,2}[:h]\d{2}(?::\d{2})?", t):
        return None
    for fmt in ("%Y-%m-%d","%d/%m/%Y"):
        try:
            return datetime.combine(datetime.strptime(d,fmt).date(),datetime.strptime(t.replace("h",":")[:5],"%H:%M").time(),TZ)
        except ValueError:
            pass
    return None

def normalize_number(value):
    if isinstance(value, bool):
        return None
    s = str(value).strip()
    return s.zfill(4) if re.fullmatch(r"[0-9]{1,4}", s) else None

def extract_numbers(row):
    # Não interpreta palpites, identificadores, datas ou arrays não identificados como resultados.
    rx = re.compile(r"numero?s?|número?s?|dezenas?|bolas?|resultados?|milha(?:r|res)",re.I)
    candidates = [(k,v) for k,v in row.items() if isinstance(v,list) and v and rx.search(k) and not re.search(r"palpite|guess|previs",k,re.I)]
    for _,v in candidates:
        values = [normalize_number(x) for x in v]
        if all(values):
            return values
    scalar = [(k,v) for k,v in row.items() if re.fullmatch(r"(?:n[uú]mero|dezena|bola|milhar)[_ -]?\d*",k,re.I)]
    if scalar:
        scalar.sort(key=lambda item:int(re.search(r"\d+$",item[0]).group()) if re.search(r"\d+$",item[0]) else 0)
        values = [normalize_number(v) for _,v in scalar]
        if all(values):
            return values
    return []

def result_record(row,now):
    if any(row.get(k) is False for k in ("completed","concluido","finalizado","publicado")):
        return None
    if any(re.search(r"pendente|aguardando|cancelad|pending|scheduled|future",str(row.get(k,"")),re.I) for k in ("status","situacao","state")):
        return None
    timestamp = source_time(row)
    nums = extract_numbers(row)
    if timestamp is None or timestamp > now or not nums:
        return None
    slots = [h for h in HOURS if h <= timestamp.hour]
    if not slots:
        return None
    # Igual à lógica do portal: associa a hora efetiva à última faixa programada.
    slot = slots[-1]
    return {"date":timestamp.date().isoformat(),"hour":f"{slot:02d}h","numbers":nums}

def save(path, text):
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text,encoding="utf-8")

def url_for(path):
    return BASE + "/" + path.as_posix().strip("/") + "/"

def date_pt(d):
    return date.fromisoformat(d).strftime("%d/%m/%Y")

CSS = """*{box-sizing:border-box}body{margin:0;color:#fcf9f2;background:#0d0c09;font:16px/1.65 system-ui,sans-serif}main{max-width:900px;margin:auto;padding:30px 20px 64px}header{border-bottom:1px solid #493718;padding-bottom:18px;display:flex;flex-wrap:wrap;gap:20px}a{color:#e7bd62;text-underline-offset:3px}h1{font-size:clamp(28px,5vw,42px);line-height:1.15}h2{font-size:24px}section{background:#191511;border:1px solid #493718;border-radius:18px;padding:22px;margin:20px 0}.numbers{display:flex;flex-wrap:wrap;gap:12px;list-style:none;padding:0;margin:15px 0}.numbers li{background:#e7bd62;color:#171007;border-radius:12px;font-size:23px;font-weight:800;padding:12px 18px}li{margin:6px 0}footer{border-top:1px solid #493718;padding-top:20px;margin-top:45px;color:#c4b58b}"""
esc = html.escape

def page(title,desc,url,body):
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title><meta name="description" content="{esc(desc,quote=True)}"><link rel="canonical" href="{esc(url,quote=True)}"><meta name="robots" content="index,follow"><meta property="og:title" content="{esc(title,quote=True)}"><meta property="og:description" content="{esc(desc,quote=True)}"><meta property="og:url" content="{esc(url,quote=True)}"><meta property="og:type" content="website"><style>{CSS}</style></head><body><main><header><a href="/">SuperBancas · Página inicial</a><a href="/resultados-lotto-trivo/">Arquivo de resultados</a></header>{body}<footer>Arquivo informativo de resultados disponíveis na fonte utilizada pelo portal. Resultados passados não indicam resultados futuros.</footer></main></body></html>
"""

def render_archive(records):
    by_day = defaultdict(list)
    for record in records.values():
        by_day[record["date"]].append(record)
    urls = [url_for(ROOT)]
    for d, draw_list in sorted(by_day.items(), reverse=True):
        day_path = ROOT / d
        urls.append(url_for(day_path))
        day_links = []
        for rec in sorted(draw_list,key=lambda r:r["hour"]):
            h = rec["hour"]
            path = day_path / h
            title = f"Resultado Lotto Trivo {h} – {date_pt(d)}"
            nums = " · ".join(rec["numbers"])
            desc = f"Resultado Lotto Trivo de {date_pt(d)}, horário {h}: {nums}."
            balls = "".join(f"<li>{esc(n)}</li>" for n in rec["numbers"])
            body = f"<h1>{esc(title)}</h1><p>Data do sorteio: <time datetime='{d}'>{date_pt(d)}</time> · Horário: {h} (Brasília)</p><section><h2>Números do resultado</h2><ol class='numbers'>{balls}</ol></section><p><a href='/{day_path.as_posix()}/'>Consultar outros resultados de {date_pt(d)}</a></p>"
            save(path/"index.html", page(title,desc,url_for(path),body))
            urls.append(url_for(path))
            day_links.append(f"<li><a href='/{path.as_posix()}/'>{h} – {esc(nums)}</a></li>")
        title = f"Resultados Lotto Trivo de {date_pt(d)}"
        save(day_path/"index.html",page(title,f"Consulte os sorteios disponíveis de {date_pt(d)} por horário.",url_for(day_path),f"<h1>{title}</h1><ul>{''.join(day_links)}</ul>"))
    links = "".join(f"<li><a href='/{ROOT.as_posix()}/{d}/'>{date_pt(d)}</a> – {len(rows)} resultado(s)</li>" for d,rows in sorted(by_day.items(),reverse=True))
    save(ROOT/"index.html", page("Histórico de resultados Lotto Trivo","Arquivo de resultados Lotto Trivo por data e horário.",url_for(ROOT),f"<h1>Histórico de resultados Lotto Trivo</h1><p>Selecione a data para consultar os sorteios disponíveis.</p><ul>{links}</ul>"))
    if len(urls)>50000:
        raise SystemExit("Limite de sitemap atingido; divida-o em sitemaps menores.")
    ET.register_namespace("",NS)
    tree = ET.Element(f"{{{NS}}}urlset")
    for url in urls:
        el = ET.SubElement(tree,f"{{{NS}}}url")
        ET.SubElement(el,f"{{{NS}}}loc").text = url
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(tree,encoding="unicode")
    save(ROOT/"sitemap.xml",xml)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture",type=Path,help="Arquivo JSON local para testes; nunca use dados fictícios em produção.")
    opts = parser.parse_args()
    if ROOT.exists() and not STATE.exists():
        raise SystemExit("Pasta resultados-lotto-trivo já existe sem arquivo de controle. Nada foi sobrescrito.")
    if opts.fixture:
        payload = json.loads(opts.fixture.read_text(encoding="utf-8"))
    else:
        request = urllib.request.Request(API,headers={"Accept":"application/json","User-Agent":"SuperBancas-Results-Archive/1.0"})
        with urllib.request.urlopen(request,timeout=50) as response:
            payload = json.load(response)
    rows = get_rows(payload)
    if not rows:
        raise SystemExit("API não retornou registros reconhecíveis. Arquivo existente preservado.")
    now = datetime.now(TZ)
    incoming = defaultdict(list)
    skipped=0
    for row in rows:
        record = result_record(row,now)
        if record:
            incoming[f"{record['date']}/{record['hour']}"].append(record)
        else:
            skipped += 1
    records = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    new=conflicts=0
    for key, candidates in incoming.items():
        variants = {tuple(r["numbers"]) for r in candidates}
        if len(variants)!=1 or (key in records and records[key]["numbers"] != candidates[0]["numbers"]):
            print("Resultado divergente; mantido para revisão manual:",key)
            conflicts+=1
            continue
        if key not in records:
            records[key]=candidates[0]
            new+=1
    print(f"Registros da API: {len(rows)} | novos: {new} | ignorados: {skipped} | divergentes: {conflicts}")
    if not records:
        print("Campos do primeiro registro (sem valores):",", ".join(map(str,rows[0].keys())))
        raise SystemExit("Nenhum resultado completo reconhecido. Confirme o formato da API.")
    render_archive(records)
    save(STATE,json.dumps(records,ensure_ascii=False,indent=2,sort_keys=True)+"\n")
    print("Sitemap:",url_for(ROOT)+"sitemap.xml")

if __name__=="__main__":
    main()
