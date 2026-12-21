"""S25 RAG lab: the same Chaand Mart question, answered with different kinds of RAG.

Run it from your chaand_agent folder (it reads shop_docs, stock.csv and orders.csv):

  uv run python rag_lab.py "my kurta got smaller after washing"            compare keyword, vector, hybrid
  uv run python rag_lab.py "my kurta got smaller after washing" --mode vector --answer
  uv run python rag_lab.py "is the waistcoat in size 42 in stock?" --mode agentic

Modes
  stuff     no search: put ALL the shop docs in the prompt            (needs an AI key for --answer)
  keyword   vectorless: match the words (BM25)                         free
  vector    embeddings: match the meaning                              free Gemini key
  hybrid    keyword + vector, ranks merged                             free Gemini key
  tree      vectorless: the AI reads the contents page and picks       AI key
  agentic   the AI decides what to search and which tool to use        AI key

--answer   also ask the AI to answer from what was found
--staff    also search the staff-only folder (customers must NEVER get this)

AI: Claude if ANTHROPIC_API_KEY is set, otherwise Gemini (GEMINI_API_KEY). Embeddings always use Gemini.
It only reads files. Nothing in the shop is changed.
"""
import argparse
import csv
import hashlib
import json
import math
import os
import pathlib
import re
import sys
from collections import Counter
from datetime import date

import guards

try:
    from dotenv import load_dotenv   # read GEMINI_API_KEY / ANTHROPIC_API_KEY from your .env file
    load_dotenv()
except ImportError:
    pass

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "gemini-embedding-001")
TOP = 3


def key(name):
    """A key from this terminal, or from Windows' saved user variables."""
    value = os.environ.get(name, "").strip()
    if value or os.name != "nt":
        return value
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, name)[0]).strip()
    except OSError:
        return ""


# ---------------------------------------------------------------- 1. CHUNK: one piece per ## section
def load_chunks(staff=False):
    folders = ["shop_docs"] + (["shop_docs_staff"] if staff else [])   # permission filter
    chunks = []
    for folder in folders:
        for path in sorted(pathlib.Path(folder).glob("*.md")):
            title, section, lines = "", "", []
            for line in path.read_text(encoding="utf-8").splitlines() + ["## END"]:
                if line.startswith("# "):
                    title = line[2:].strip()
                elif line.startswith("## "):
                    if section and lines:
                        chunks.append({"id": f"{path.stem} > {section}", "source": str(path),
                                       "text": f"{title}: {section}\n" + " ".join(lines).strip()})
                    section, lines = line[3:].strip(), []
                elif line.strip():
                    lines.append(line.strip())
    if not chunks:
        sys.exit("No shop_docs folder here. Run this from your chaand_agent folder.")
    return chunks


# ---------------------------------------------------------------- 2a. KEYWORD search (BM25), no vectors
STOP = set("a an and are at be by can do does for from has have how i if in is it its me my of on or our "
           "so that the their there this to was we what when where which who why will with you your".split())


def words(text):
    return [w for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower()) if w not in STOP]


def keyword_search(question, chunks, k1=1.5, b=0.75):
    docs = [words(c["text"]) for c in chunks]
    avg = sum(map(len, docs)) / len(docs)
    q = words(question)
    scores = []
    for c, d in zip(chunks, docs):
        tf, score = Counter(d), 0.0
        for w in q:
            n = sum(1 for other in docs if w in other)          # how many chunks have this word
            if not n:
                continue
            idf = math.log(1 + (len(docs) - n + 0.5) / (n + 0.5))  # rare words count more
            score += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * len(d) / avg))
        scores.append((score, c))
    return sorted(scores, key=lambda s: -s[0])


# ---------------------------------------------------------------- 2b. VECTOR search (embeddings)
def embed(texts):
    from google import genai
    gkey = key("GEMINI_API_KEY")
    if not gkey:
        sys.exit("Vector search needs a free Gemini key (GEMINI_API_KEY). Keyword search works without one.")
    client = genai.Client(api_key=gkey)
    out = []
    for i in range(0, len(texts), 50):
        r = client.models.embed_content(model=EMBED_MODEL, contents=texts[i:i + 50])
        out += [e.values for e in r.embeddings]
    return out


def vectors_for(chunks):
    """Embed every chunk once and keep the numbers in .rag_vectors.json (embedding costs a call)."""
    cache_file = pathlib.Path(".rag_vectors.json")
    cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
    ids = [hashlib.sha1((EMBED_MODEL + c["text"]).encode()).hexdigest() for c in chunks]
    missing = [i for i, h in enumerate(ids) if h not in cache]
    if missing:
        print(f"(embedding {len(missing)} chunks with {EMBED_MODEL}, once)")
        for i, v in zip(missing, embed([chunks[i]["text"] for i in missing])):
            cache[ids[i]] = v
        cache_file.write_text(json.dumps(cache))
    return [cache[h] for h in ids]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def vector_search(question, chunks):
    q = embed([question])[0]
    return sorted(((cosine(q, v), c) for v, c in zip(vectors_for(chunks), chunks)), key=lambda s: -s[0])


# ---------------------------------------------------------------- 2c. HYBRID: merge the two rankings
def hybrid_search(question, chunks, k=60):
    score = Counter()
    keyword = [(s, c) for s, c in keyword_search(question, chunks) if s > 0]   # only chunks with a word match
    for ranking in (keyword[:10], vector_search(question, chunks)[:10]):        # top 10 of each list
        for rank, (_, c) in enumerate(ranking):
            score[c["id"]] += 1 / (k + rank + 1)        # reciprocal rank fusion: high in either list wins
    by_id = {c["id"]: c for c in chunks}
    return [(s, by_id[i]) for i, s in score.most_common()]


# ---------------------------------------------------------------- the AI (Claude or Gemini)
def ask_ai(system, prompt):
    if key("ANTHROPIC_API_KEY"):
        import anthropic
        client = anthropic.Anthropic(api_key=key("ANTHROPIC_API_KEY"), max_retries=4, timeout=60.0)
        r = client.messages.create(model=CLAUDE_MODEL, max_tokens=800, system=system,
                                   messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in r.content if b.type == "text").strip()
    if key("GEMINI_API_KEY"):
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key("GEMINI_API_KEY"))
        r = client.models.generate_content(model=GEMINI_MODEL, contents=prompt,
                                           config=types.GenerateContentConfig(system_instruction=system))
        return (r.text or "").strip()
    sys.exit("This mode needs an AI key: ANTHROPIC_API_KEY or GEMINI_API_KEY.")


def ai_name():
    return f"Claude {CLAUDE_MODEL}" if key("ANTHROPIC_API_KEY") else f"Gemini {GEMINI_MODEL}"


SYSTEM = ("You are the Chaand Mart help desk. Answer ONLY from the documents given. If they don't "
          "contain the answer, say you don't know and suggest help@chaandmart.com. Two or three sentences. "
          + guards.FENCE_RULE)


def answer_from(question, found):
    docs = "\n\n".join(guards.fence_untrusted(c["text"], c["id"])[0] for c in found)
    return ask_ai(SYSTEM, f"{docs}\n\nCustomer question: {question}")


# ---------------------------------------------------------------- 3. TREE: the AI picks from a contents page
def tree_pick(question, chunks):
    contents = "\n".join(f"{i}. {c['id']}" for i, c in enumerate(chunks))
    reply = ask_ai("You choose which sections of a shop's documents to read. Reply with up to 3 section "
                   "numbers, comma-separated, and nothing else.",
                   f"Contents:\n{contents}\n\nQuestion: {question}")
    picked = [int(n) for n in re.findall(r"\d+", reply) if int(n) < len(chunks)][:TOP]
    return [chunks[i] for i in picked]


# ---------------------------------------------------------------- 4. AGENTIC: the AI decides, step by step
CODES = {"cm-kr-101": "Blue khaddar kurta", "cm-kh-201": "Embroidered khussa, golden",
         "cm-kp-301": "Men's white cotton kurta pajama", "cm-wc-401": "Men's grey wool-blend waistcoat",
         "cm-sk-501": "Black cotton shalwar kameez"}


def check_stock(item, size):
    """Live stock from stock.csv: the row whose item name shares the most words with what the AI asked."""
    asked = item.lower()
    for code, name in CODES.items():
        if code in asked:
            asked = name.lower()
    best, best_overlap = None, 0
    with open("stock.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            overlap = len(set(words(asked)) & set(words(row["item"])))
            if row["size"].lower() == str(size).lower() and overlap > best_overlap:
                best, best_overlap = row, overlap
    if not best:
        return "No such item and size."
    return f"{best['item']}, size {best['size']}: {best['pieces']} in stock"


def order_status(order_id, customer):
    with open("orders.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["order_id"] == str(order_id) and row["customer"].lower().startswith(customer.lower()):
                return f"Order {order_id}: {row['item']}, size {row['size']}, {row['status']}"
    return "No order with that number and name."


AGENT_SYSTEM = (
    "You are the Chaand Mart help desk agent. You can take ONE action per reply. Reply with JSON only:\n"
    '{"action": "search_docs", "query": "..."}             search the shop\'s policy and guide documents\n'
    '{"action": "check_stock", "item": "...", "size": "..."} live stock for one item and size\n'
    '{"action": "order_status", "order_id": "...", "customer": "..."}  only with a number AND name the '
    "customer gave\n"
    '{"action": "answer", "text": "..."}                     your final answer, 2 to 4 sentences\n'
    "Search before you answer policy questions. Check live stock before saying a size is available. "
    "For an exchange, look up the order first if the customer gave its number and name. "
    f"Today is {date.today():%d %B %Y}. You can't make changes: tell the customer what is possible. "
    + guards.FENCE_RULE)


def agentic(question, chunks, search):
    notes = f"Customer question: {question}"
    for step in range(1, 7):                               # at most 6 steps, then stop
        reply = ask_ai(AGENT_SYSTEM, notes)
        m = re.search(r"\{.*\}", reply, re.S)
        try:
            act = json.loads(m.group(0)) if m else {"action": "answer", "text": reply}
        except json.JSONDecodeError:
            act = {"action": "answer", "text": reply}
        a = act.get("action")
        if a == "search_docs":
            found = [c for _, c in search(act.get("query", question), chunks)[:2]]
            result = "\n".join(guards.fence_untrusted(c["text"], c["id"])[0] for c in found)
            print(f"  step {step}: AI searches the docs for '{act.get('query')}'  -> {[c['id'] for c in found]}")
        elif a == "check_stock":
            result = check_stock(act.get("item", ""), act.get("size", ""))
            print(f"  step {step}: AI checks live stock: {act.get('item')}, {act.get('size')}  -> {result}")
        elif a == "order_status":
            result = order_status(act.get("order_id", ""), act.get("customer", ""))
            print(f"  step {step}: AI looks up order {act.get('order_id')} for {act.get('customer')}  -> {result}")
        else:
            return act.get("text", reply)
        notes += f"\n\nYou did: {json.dumps(act)}\nResult:\n{result}"
    return "(stopped after 6 steps)"


# ---------------------------------------------------------------- run
def show(label, ranked):
    print(f"\n{label}")
    for score, c in ranked[:TOP]:
        print(f"  {score:6.3f}  {c['id']}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("question")
    p.add_argument("--mode", default="compare",
                   choices=["compare", "stuff", "keyword", "vector", "hybrid", "tree", "agentic"])
    p.add_argument("--answer", action="store_true")
    p.add_argument("--staff", action="store_true")
    a = p.parse_args()
    chunks = load_chunks(a.staff)
    print(f"Question: {a.question}\n{len(chunks)} chunks from "
          f"{'shop_docs + shop_docs_staff' if a.staff else 'shop_docs'}")

    if a.mode == "compare":
        show("KEYWORD (vectorless, BM25)", keyword_search(a.question, chunks))
        show(f"VECTOR ({EMBED_MODEL})", vector_search(a.question, chunks))
        show("HYBRID (both, ranks merged)", hybrid_search(a.question, chunks))
        return
    if a.mode == "stuff":
        found = chunks
        size = sum(len(c["text"]) for c in chunks)
        print(f"\nSTUFF: no search. All {len(chunks)} chunks go in the prompt: {size:,} characters, "
              f"about {size // 4:,} tokens, on EVERY question.")
    elif a.mode in ("keyword", "vector", "hybrid"):
        ranked = {"keyword": keyword_search, "vector": vector_search, "hybrid": hybrid_search}[a.mode](
            a.question, chunks)
        show(a.mode.upper(), ranked)
        found = [c for _, c in ranked[:TOP]]
    elif a.mode == "tree":
        print(f"\nTREE: {ai_name()} reads the contents page ({len(chunks)} section titles) and picks")
        found = tree_pick(a.question, chunks)
        for c in found:
            print(f"  picked  {c['id']}")
    else:
        search = hybrid_search if key("GEMINI_API_KEY") else keyword_search
        print(f"\nAGENTIC: {ai_name()} decides each step (search = {search.__name__})")
        print(f"\nANSWER: {agentic(a.question, chunks, search)}")
        return
    if a.answer:
        print(f"\nANSWER ({ai_name()}): {answer_from(a.question, found)}")


if __name__ == "__main__":
    main()
