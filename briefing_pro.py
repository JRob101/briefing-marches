import os
from datetime import datetime
import feedparser
import requests
import yfinance as yf
from google import genai

MARKET_TICKERS = {
    "S&P 500": "^GSPC",
    "Nasdaq 100": "^NDX",
    "Stoxx 600": "^STOXX",
    "CAC 40": "^FCHI",
    "Nikkei 225": "^N225",
    "VIX": "^VIX",
    "US Treasury 10Y (%)": "^TNX",
    "EUR/USD": "EURUSD=X",
    "EUR/JPY": "EURJPY=X",
    "Brent (USD/bbl)": "BZ=F",
    "Bitcoin (EUR)": "BTC-EUR",
    "Or (USD/oz)": "GC=F",
}

CANDIDATE_MEGACAPS = [
    "AAPL", "NVDA", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "AVGO",
    "TSM", "BRK-B", "LLY", "WMT", "JPM", "V", "MA", "XOM", "JNJ",
    "SPCX", "2222.SR", "000660.KS", "MU", "AMD", "ASML", "CSCO", "ABBV"
]

RSS_FEEDS = {
    "Les Échos / Bourse": "https://www.lesechos.fr/rss/rss_finance_marches.xml",
    "ZoneBourse": "https://www.zonebourse.com/rss/news/actualites.rss",
    "CNBC Markets": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
    "Yahoo Finance": "https://finance.yahoo.com/news/rssindex",
    "Macro / OAT / Bund": "https://news.google.com/rss/search?q=OAT+10+ans+OR+Bund+OR+BCE+OR+Fed+OR+taux+souverains&hl=fr&gl=FR&ceid=FR:fr",
}

def fetch_market_snapshot():
    results = {}
    eurusd = None
    for name, symbol in MARKET_TICKERS.items():
        try:
            hist = yf.Ticker(symbol).history(period="5d")
            if len(hist) >= 2:
                last = float(hist["Close"].iloc[-1])
                prev = float(hist["Close"].iloc[-2])
                pct = ((last - prev) / prev) * 100
                results[name] = {"last": last, "prev": prev, "pct": pct}
                if name == "EUR/USD":
                    eurusd = last
        except Exception as e:
            results[name] = {"error": str(e)}

    if "Or (USD/oz)" in results and eurusd and "last" in results["Or (USD/oz)"]:
        gold_eur_last = results["Or (USD/oz)"]["last"] / eurusd
        gold_eur_prev = results["Or (USD/oz)"]["prev"] / results["EUR/USD"]["prev"]
        pct = ((gold_eur_last - gold_eur_prev) / gold_eur_prev) * 100
        results["Or (EUR/oz)"] = {"last": gold_eur_last, "prev": gold_eur_prev, "pct": pct}

    return results

def fetch_dynamic_top_15():
    companies = []
    for sym in CANDIDATE_MEGACAPS:
        try:
            info = yf.Ticker(sym).info
            mcap = info.get("marketCap")
            name = info.get("shortName", sym)
            price = info.get("currentPrice") or info.get("regularMarketPrice")
            currency = info.get("currency", "USD")
            if mcap:
                fx = {"SAR": 0.27, "KRW": 0.0007, "EUR": 1.08}.get(currency, 1.0)
                mcap_usd_b = (mcap * fx) / 1e9
                companies.append({
                    "ticker": sym, "name": name, "mcap_b": mcap_usd_b,
                    "price": price, "currency": currency,
                })
        except Exception:
            continue
    companies.sort(key=lambda x: x["mcap_b"], reverse=True)
    return companies[:15]

def fetch_news_articles(max_per_feed=6):
    articles = []
    for source, url in RSS_FEEDS.items():
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:max_per_feed]:
                title = entry.get("title", "")
                summary = entry.get("summary", "")[:300]
                articles.append(f"[{source}] {title} — {summary}")
        except Exception:
            continue
    return "\n".join(articles)

def generate_report_body(snapshot, top15, news_text):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    today = datetime.now().strftime("%d/%m/%Y")

    snapshot_str = "\n".join([
        f"- {k}: {v['last']:.2f} ({'+' if v['pct'] >= 0 else ''}{v['pct']:.2f}%)"
        if "last" in v else f"- {k}: indisponible"
        for k, v in snapshot.items()
    ])
    top15_str = "\n".join([
        f"{i+1}. {c['name']} ({c['ticker']}) — ~{c['mcap_b']:.1f} Md$ (Cours: {c['price']} {c['currency']})"
        for i, c in enumerate(top15)
    ])

    prompt = f"""
Tu es stratégiste multi-actifs dans une banque d'investissement. Rédige le Briefing Macro & Marchés du {today} en français.
Objectif : 10 à 15 minutes de lecture (environ 2 000 à 2 500 mots), structuré, analytique, factuel.
Utilise exclusivement les données et dépêches ci-dessous. N'invente aucun chiffre manquant (si l'OAT 10 ans, le Bund ou le spread exact manquent, signale-le clairement).

Retourne UNIQUEMENT le contenu HTML interne (sans <html>, <head>, <body> ni balises ```html).
Utilise <h2>, <h3>, <p>, <ul>, <li>, <table>, <thead>, <tbody>, <tr>, <th>, <td>.

Plan :
1. Résumé exécutif (3 points clés)
2. Tableau de bord des marchés (tous les actifs demandés) + analyse inter-actifs
3. Politique monétaire, Taux souverains & Macro (BCE, Fed, BoJ, OAT/Bund)
4. Revue de presse & Catalyseurs (en citant les sources/journaux)
5. Top 15 mondial des capitalisations boursières (tableau complet + analyse)
6. Points de vigilance pour la séance

--- DONNÉES DE MARCHÉ ---
{snapshot_str}

--- TOP 15 MONDIAL ---
{top15_str}

--- DÉPÊCHES ET ARTICLES ---
{news_text}
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
    )
    text = response.text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return text

def build_html_page(body_html):
    today_human = datetime.now().strftime("%d/%m/%Y")
    today_slug = datetime.now().strftime("%Y-%m-%d")

    full_html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Briefing Marchés — {today_human}</title>
  <style>
    :root {{ --bg: #ffffff; --fg: #18181b; --muted: #52525b; --card: #f4f4f5; --border: #e4e4e7; --accent: #2563eb; }}
    @media (prefers-color-scheme: dark) {{
      :root {{ --bg: #09090b; --fg: #f4f4f5; --muted: #a1a1aa; --card: #18181b; --border: #27272a; --accent: #60a5fa; }}
    }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--fg); line-height: 1.65; margin: 0; padding: 16px; }}
    main {{ max-width: 780px; margin: 0 auto; padding-bottom: 48px; }}
    header {{ border-bottom: 1px solid var(--border); padding-bottom: 12px; margin-bottom: 24px; }}
    h1 {{ font-size: 1.6rem; margin: 0 0 6px 0; }}
    .meta {{ color: var(--muted); font-size: 0.9rem; }}
    h2 {{ font-size: 1.25rem; margin-top: 32px; color: var(--accent); border-bottom: 1px solid var(--border); padding-bottom: 4px; }}
    h3 {{ font-size: 1.05rem; margin-top: 20px; }}
    table {{ width: 100%; border-collapse: collapse; margin: 16px 0; font-size: 0.9rem; display: block; overflow-x: auto; }}
    th, td {{ border: 1px solid var(--border); padding: 8px 10px; text-align: left; white-space: nowrap; }}
    th {{ background: var(--card); }}
    ul {{ padding-left: 20px; }}
    li {{ margin-bottom: 6px; }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>Briefing Macro & Marchés</h1>
      <div class="meta">Édition du {today_human} • 10–15 min de lecture</div>
    </header>
    {body_html}
  </main>
</body>
</html>"""

    os.makedirs("docs", exist_ok=True)
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(full_html)
    with open(f"docs/{today_slug}.html", "w", encoding="utf-8") as f:
        f.write(full_html)

def send_ntfy_link():
    topic = os.environ["NTFY_TOPIC"].strip()
    for prefix in ("https://ntfy.sh/", "http://ntfy.sh/"):
        if topic.startswith(prefix):
            topic = topic[len(prefix):]
    topic = topic.strip("/")

    page_url = os.environ["PAGES_URL"].strip()
    today = datetime.now().strftime("%d/%m/%Y")

    message = f"Le rapport marchés & Top 15 du {today} est en ligne :\n{page_url}"

    requests.post(
        f"https://ntfy.sh/{topic}",
        data=message.encode("utf-8"),
        headers={
            "Title": "Briefing Bourse 9h prêt",
            "Click": page_url,
            "Actions": f"view, Ouvrir le rapport, {page_url}",
            "Tags": "newspaper",
        },
        timeout=15,
    )

if __name__ == "__main__":
    snapshot = fetch_market_snapshot()
    top15 = fetch_dynamic_top_15()
    news_text = fetch_news_articles()
    body_html = generate_report_body(snapshot, top15, news_text)
    build_html_page(body_html)
    send_ntfy_link()