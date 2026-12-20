"""
skills/study/opendsa.py - Hämtar OpenDSA-boken för TDDD86 till Obsidian.

    ./venv/bin/python -m skills.study.opendsa            (hela boken)
    ./venv/bin/python -m skills.study.opendsa 10 11      (bara kapitel 10 och 11)

Varje kapitel blir en Markdown-fil i Kurser/Underlag/TDDD86/OpenDSA/, med modulerna som
rubriker och en länk till sidan på OpenDSA. Formler blir Obsidian-matte ($…$), kod blir
kodblock och bilderna sparas i Bilder/. Bildspel och övningar fungerar bara på webben,
så de blir en rad med namn och länk.

Filerna skrivs om varje gång skriptet körs, så egna anteckningar ska ligga någon
annanstans (t.ex. Ämnen/). Inget går till AI:n; det är vanlig text som läses om.
OpenDSA är MIT-licensierat, så det är okej att ha en egen kopia.
"""

import re
import sys
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import requests

from skills.study.course_notes import vault_dir

# ida.liu.se utan www har fel certifikat, så www måste vara med
BOOK_URL = "https://www.ida.liu.se/opendsa/Books/TDDD86F26/html/"
PAUSE = 0.5                 # sekunder mellan sidorna, för att inte belasta servern
VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "col", "area", "base"}
AUTO_CLOSE = {"dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "li": {"li"}, "p": {"p"}}
# Delar av sidan som bara är knappar, inloggning och liknande
SKIP_CLASSES = {"prof_indicators", "headerlink", "jsavcontrols", "jsavcanvas", "jsavcounter",
                "jsavsettings", "jsavoutput", "bottomnav", "footer", "topnav"}


def default_folder() -> Path:
    return vault_dir() / "Kurser" / "Underlag" / "TDDD86" / "OpenDSA"


# --- Ett litet träd av HTML:en, så att den blir lätt att gå igenom ---

@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)   # Node eller str

    @property
    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def find(self, test) -> "Node | None":
        """Första noden (i dokumentordning) som uppfyller test."""
        for child in self.children:
            if isinstance(child, Node):
                if test(child):
                    return child
                hit = child.find(test)
                if hit:
                    return hit
        return None

    def find_all(self, test) -> list["Node"]:
        out = []
        for child in self.children:
            if isinstance(child, Node):
                if test(child):
                    out.append(child)
                out += child.find_all(test)
        return out

    def text(self) -> str:
        return "".join(c if isinstance(c, str) else c.text() for c in self.children)


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        # Som i webbläsaren: en ny <dt>, <dd>, <li> eller <p> stänger en öppen av samma sort
        # (ordlistan har t.ex. en <dt> utan </dt>)
        while len(self.stack) > 1 and self.stack[-1].tag in AUTO_CLOSE.get(tag, ()):
            self.stack.pop()
        node = Node(tag, {k: v or "" for k, v in attrs})
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        # Stäng ner till närmaste öppna tagg med samma namn (HTML är inte alltid prydlig)
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def parse_html(html: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(html)
    return builder.root


# --- Innehållsförteckningen ---

@dataclass
class Module:
    number: str      # "10.3"
    title: str       # "Sample Hash Functions"
    file: str        # "HashFuncExamp.html"


@dataclass
class Chapter:
    number: int
    title: str
    modules: list[Module]


def parse_index(html: str) -> list[Chapter]:
    """Kapitlen och modulerna ur bokens index.html."""
    chapters = []
    for section in parse_html(html).find_all(lambda n: n.tag == "div" and "section" in n.classes):
        h1 = section.find(lambda n: n.tag == "h1")
        m = re.match(r"Chapter\s+(\d+)\s+(.+)", _clean(h1.text()) if h1 else "")
        if not m:
            continue
        modules = []
        for li in section.find_all(lambda n: n.tag == "li" and "toctree-l1" in n.classes):
            a = li.find(lambda n: n.tag == "a")
            mm = re.match(r"(\d+\.\d+)\.\s*(.+)", _clean(a.text()))
            if a and mm:
                title = re.sub(r"\\\((.*?)\\\)", r"$\1$", mm.group(2))    # \(\Theta\) -> $\Theta$
                modules.append(Module(mm.group(1), title, a.attrs.get("href", "")))
        chapters.append(Chapter(int(m.group(1)), m.group(2), modules))
    return chapters


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\xa0", " ")).replace("¶", "").strip()


# --- En modul till Markdown ---

class _Markdown:
    """Gör om modulens innehåll till Markdown. Bilderna samlas i self.images."""

    def __init__(self, page_url: str):
        self.page_url = page_url
        self.images: list[str] = []      # sökvägar relativt boken, t.ex. "_images/HashNormal.png"

    def blocks(self, node: Node, depth: int = 0) -> str:
        return "".join(self.block(c, depth) for c in node.children)

    def block(self, n, depth: int) -> str:
        if isinstance(n, str):
            return re.sub(r"\s+", " ", n) if n.strip() else ""
        if n.tag in ("script", "style", "form") or n.classes & SKIP_CLASSES:
            return ""
        if n.tag in ("h1", "h2", "h3", "h4", "h5"):
            # Modulens h1 blir ## (kapitlet är #), h2 blir ### osv.
            level = min(int(n.tag[1]) + 1, 6)
            return f"\n\n{'#' * level} {_clean(self.inline(n))}\n\n"     # inline: formler blir $…$
        if "ssAV" in n.classes or "embedContainer" in n.classes or "avembed" in n.classes:
            name = n.attrs.get("data-long-name") or n.attrs.get("data-exer-name") or "Övning"
            kind = "Bildspel" if n.attrs.get("data-type") == "ss" else "Övning"
            return f"\n\n> [!example] {kind}: {name}\n> Görs på [OpenDSA]({self.page_url}).\n\n"
        if n.tag == "div" and "math" in n.classes:
            # Formeln står mellan \[ och \]; numret "(1)" före den hoppas över
            tex = n.text()
            m = re.search(r"\\\[(.*)\\\]", tex, re.S)
            return f"\n\n$$\n{(m.group(1) if m else tex).strip()}\n$$\n\n"
        if n.tag == "div" and any(c.startswith("highlight-") for c in n.classes):
            lang = next(c[len("highlight-"):] for c in n.classes if c.startswith("highlight-"))
            lang = {"c++": "cpp", "guess": "", "none": "", "text": ""}.get(lang, lang)
            pre = n.find(lambda x: x.tag == "pre")
            code = (pre.text() if pre else n.text()).rstrip()
            return f"\n\n```{lang}\n{code}\n```\n\n"
        if n.tag == "pre":
            return f"\n\n```\n{n.text().rstrip()}\n```\n\n"
        if n.tag == "p":
            text = self.inline(n).strip()
            return f"\n\n{text}\n\n" if text else ""
        if n.tag in ("ul", "ol"):
            return "\n\n" + self.list_items(n, depth) + "\n\n"
        if n.tag == "table":
            return self.table(n)
        if n.tag == "dl":
            out = []
            for c in n.children:
                if isinstance(c, Node) and c.tag == "dt":
                    out.append(f"\n**{self.inline(c).strip()}**")
                elif isinstance(c, Node) and c.tag == "dd":
                    out.append(": " + self.blocks(c, depth).strip().replace("\n\n", "\n"))
            return "\n\n" + "\n".join(out) + "\n\n"
        if n.tag == "img":
            return self.image(n)
        if n.tag == "blockquote":
            inner = self.blocks(n, depth).strip()
            return "\n\n" + "\n".join("> " + line for line in inner.splitlines()) + "\n\n"
        # Figurer, avsnitt och andra behållare: gå in i dem
        has_blocks = any(isinstance(c, Node) and c.tag in (
            "p", "div", "pre", "ul", "ol", "table", "img", "h1", "h2", "h3", "h4", "dl", "blockquote")
            for c in n.children)
        if has_blocks:
            return self.blocks(n, depth)
        if n.tag in ("div", "section", "figure", "center"):
            text = self.inline(n).strip()
            return f"\n\n{text}\n\n" if text else ""
        return self.inline(n)      # länkar, span och annat i löpande text

    def inline(self, n) -> str:
        if isinstance(n, str):
            return re.sub(r"\s+", " ", n)
        if n.tag in ("script", "style") or n.classes & SKIP_CLASSES:
            return ""
        if n.tag == "span" and "math" in n.classes:
            tex = n.text().strip()
            tex = re.sub(r"^\\\(|\\\)$", "", tex).strip()
            return f"${tex}$"
        if n.tag == "code" or (n.tag == "tt"):
            return f"`{n.text().strip()}`"
        inner = "".join(self.inline(c) for c in n.children)
        if n.tag in ("strong", "b"):
            return f"**{inner.strip()}**" if inner.strip() else ""
        if n.tag in ("em", "i"):
            return f"*{inner.strip()}*" if inner.strip() else ""
        if n.tag == "br":
            return "\n"
        if n.tag == "img":
            return self.image(n)
        return inner

    def list_items(self, n: Node, depth: int) -> str:
        lines = []
        for i, li in enumerate((c for c in n.children if isinstance(c, Node) and c.tag == "li"), 1):
            marker = f"{i}." if n.tag == "ol" else "-"
            parts, nested = [], []
            for c in li.children:
                if isinstance(c, Node) and c.tag in ("ul", "ol"):
                    nested.append(self.list_items(c, depth + 1))
                elif isinstance(c, Node) and c.tag == "p":
                    parts.append(self.inline(c).strip())
                else:
                    parts.append(self.inline(c))
            text = re.sub(r"\s+", " ", " ".join(parts)).strip()
            lines.append("    " * depth + f"{marker} {text}")
            lines += nested
        return "\n".join(lines)

    def table(self, n: Node) -> str:
        rows = []
        for tr in n.find_all(lambda x: x.tag == "tr"):
            cells = [self.inline(c).strip().replace("|", "\\|")
                     for c in tr.children if isinstance(c, Node) and c.tag in ("td", "th")]
            if cells:
                rows.append(cells)
        if not rows:
            return ""
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n\n" + "\n".join(lines) + "\n\n"

    def image(self, n: Node) -> str:
        src = n.attrs.get("src", "")
        if not src or src.startswith(("_static/", "http", "data:")):
            return ""     # knappar och ikoner
        self.images.append(src)
        return f"\n\n![[{Path(src).name}]]\n\n"


def module_markdown(html: str, page_url: str) -> tuple[str, list[str]]:
    """En moduls innehåll som Markdown, och vilka bilder den använder."""
    root = parse_html(html)
    content = root.find(lambda n: n.tag == "div" and "section" in n.classes)
    if content is None:
        return "", []
    md = _Markdown(page_url)
    text = md.blocks(content)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, md.images


def chapter_markdown(chapter: Chapter, modules: list[tuple[Module, str]]) -> str:
    """Hela kapitlet: rubrik, länkar och modulerna efter varandra."""
    lines = [
        "---",
        f"kapitel: {chapter.number}",
        "källa: OpenDSA TDDD86 Fall 2026",
        "---",
        f"# Kapitel {chapter.number} – {chapter.title}",
        "",
        "*Hämtad från OpenDSA av Bengan. Filen skrivs om nästa gång boken hämtas, så skriv "
        "egna anteckningar i en annan fil.*",
        "",
    ]
    lines += [f"- [{m.number} {m.title}]({BOOK_URL}{m.file})" for m, _ in modules]
    for m, body in modules:
        # Modulens egen h1 ("10.3. Sample Hash Functions") blir rubriken på nivå 2
        lines += ["", "---", "", body or f"## {m.number} {m.title}\n\n*(Tom sida)*"]
    return "\n".join(lines).rstrip() + "\n"


def _file_name(chapter: Chapter) -> str:
    title = re.sub(r'[\\/:*?"<>|]', "", chapter.title)
    return f"Kap {chapter.number:02d} {title}.md"


def index_markdown(chapters: list[Chapter]) -> str:
    lines = ["# OpenDSA – TDDD86", "",
             f"Boken: {BOOK_URL}", "",
             "*Hämtad av Bengan (`python -m skills.study.opendsa`). En fil per kapitel.*", ""]
    for c in chapters:
        lines.append(f"- [[{_file_name(c)[:-3]}]] ({len(c.modules)} moduler)")
    return "\n".join(lines) + "\n"


# --- Hämtning ---

def fetch(url: str) -> bytes:
    # requests har egna certifikat (Python från python.org saknar dem)
    resp = requests.get(url, headers={"User-Agent": "Bengan (personlig studieassistent)"}, timeout=30)
    resp.raise_for_status()
    return resp.content


def download(folder: Path | None = None, only: set[int] | None = None, log=print) -> list[Path]:
    """Hämtar boken (eller bara kapitlen i only) och skriver Markdown-filerna. Returnerar filerna."""
    folder = folder or default_folder()
    images_dir = folder / "Bilder"
    images_dir.mkdir(parents=True, exist_ok=True)

    chapters = parse_index(fetch(BOOK_URL).decode("utf-8"))
    (folder / "OpenDSA.md").write_text(index_markdown(chapters), encoding="utf-8")
    written = []
    for chapter in chapters:
        if only and chapter.number not in only:
            continue
        modules = []
        for m in chapter.modules:
            time.sleep(PAUSE)
            page_url = BOOK_URL + m.file
            body, images = module_markdown(fetch(page_url).decode("utf-8"), page_url)
            for src in images:
                target = images_dir / Path(src).name
                if not target.exists():
                    time.sleep(PAUSE)
                    try:
                        target.write_bytes(fetch(BOOK_URL + src))
                    except OSError as e:
                        log(f"  bilden {src} gick inte att hämta: {e}")
            modules.append((m, body))
        path = folder / _file_name(chapter)
        path.write_text(chapter_markdown(chapter, modules), encoding="utf-8")
        written.append(path)
        log(f"Kapitel {chapter.number} {chapter.title}: {len(modules)} moduler")
    return written


if __name__ == "__main__":
    wanted = {int(a) for a in sys.argv[1:] if a.isdigit()} or None
    files = download(only=wanted)
    print(f"Klart: {len(files)} kapitel i {default_folder()}")
