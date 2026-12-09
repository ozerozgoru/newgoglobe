"""Onay modu: her gönderi için GitHub'da bir "issue" açılır (kareler + metin önizlemesi).
GitHub mobil uygulamasında issue'ya 👍 bırakırsan paylaşılır, 👎 bırakırsan paylaşılmaz.
Saati geçmiş ama sonradan onaylanan gönderi, aynı gün bir sonraki saatlik çalışmada paylaşılır."""
from __future__ import annotations

import os
from pathlib import Path

import requests

from common import ROOT, log, read_json, write_json

API = "https://api.github.com"


def _repo() -> str:
    return os.environ.get("GITHUB_REPOSITORY", "")


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.environ.get('GITHUB_TOKEN', '')}",
            "Accept": "application/vnd.github+json"}


def enabled() -> bool:
    return bool(os.environ.get("GITHUB_TOKEN") and _repo())


def _raw(path: Path) -> str:
    rel = path.resolve().relative_to(ROOT).as_posix()
    return f"https://raw.githubusercontent.com/{_repo()}/main/{rel}"


def open_issue(folder: Path, meta: dict) -> int | None:
    if not enabled():
        log.info("GITHUB_TOKEN yok, onay issue'su açılmadı")
        return None
    imgs = sorted(p for p in folder.glob("*.jpg") if p.name != "story.jpg")
    gallery = " ".join(f'<img src="{_raw(p)}" width="160">' for p in imgs)
    slides = "\n".join(f"{i}. **{s['title']}** — {s['text']}" for i, s in enumerate(meta["slides"], 1))
    notes = "\n".join(f"- {n}" for n in meta.get("review_notes", [])) or "- yok"
    body = f"""### 👍 = paylaş · 👎 = paylaşma

**Saat:** {folder.parent.name} {meta['slot']}  ·  **Sütun:** {meta.get('pillar')}

{gallery}

**Kareler**
{slides}

**Açıklama**
```
{meta['final_caption']}
```

**Doğrulama editörünün düzeltmeleri**
{notes}

<sub>Onaylamazsan gönderi paylaşılmaz. Saati geçtikten sonra onaylarsan bir sonraki saatlik çalışmada paylaşılır.</sub>
"""
    title = f"Onay: {folder.parent.name} {meta['slot']} — {meta['cover_headline'].replace('*', '')}"
    r = requests.post(f"{API}/repos/{_repo()}/issues", headers=_headers(),
                      json={"title": title[:250], "body": body, "labels": ["onay-bekliyor"]}, timeout=30)
    if not r.ok:
        log.warning("Onay issue'su açılamadı: %s %s", r.status_code, r.text[:200])
        return None
    return r.json()["number"]


def _decision(issue: int) -> str | None:
    """Depo sahibinin tepkisine bakar: +1 -> 'approve', -1 -> 'reject'."""
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", _repo().split("/")[0])
    r = requests.get(f"{API}/repos/{_repo()}/issues/{issue}/reactions", headers=_headers(), timeout=30)
    if not r.ok:
        return None
    mine = [x["content"] for x in r.json() if x["user"]["login"].lower() == owner.lower()]
    if "-1" in mine:
        return "reject"
    if "+1" in mine or "heart" in mine or "rocket" in mine:
        return "approve"
    return None


def close_issue(issue: int, comment: str, label: str) -> None:
    if not (enabled() and issue):
        return
    requests.post(f"{API}/repos/{_repo()}/issues/{issue}/comments", headers=_headers(),
                  json={"body": comment}, timeout=30)
    requests.patch(f"{API}/repos/{_repo()}/issues/{issue}", headers=_headers(),
                   json={"state": "closed", "labels": [label]}, timeout=30)


def sync(day_folder: Path) -> None:
    """Bugünün onay bekleyen gönderilerinin kararlarını okuyup post.json'a yazar."""
    if not enabled():
        return
    for meta_path in sorted(day_folder.glob("*/post.json")):
        meta = read_json(meta_path)
        issue = meta.get("issue")
        if not issue or meta.get("instagram") or meta.get("rejected") or meta.get("approved"):
            continue
        decision = _decision(issue)
        if decision == "approve":
            meta["approved"] = True
            log.info("Onaylandı: %s", meta_path.parent)
        elif decision == "reject":
            meta["rejected"] = True
            close_issue(issue, "👎 Paylaşılmayacak.", "reddedildi")
            log.info("Reddedildi: %s", meta_path.parent)
        write_json(meta_path, meta)


def expire_old(today_folder: Path, queue: Path) -> None:
    """Önceki günlerden kalan, kararsız issue'ları kapatır."""
    if not enabled():
        return
    for meta_path in queue.glob("*/*/post.json"):
        if meta_path.parent.parent == today_folder:
            continue
        meta = read_json(meta_path)
        if meta.get("issue") and not meta.get("instagram") and not meta.get("expired") and not meta.get("rejected"):
            close_issue(meta["issue"], "⌛ Günü geçti, paylaşılmadı.", "suresi-doldu")
            meta["expired"] = True
            write_json(meta_path, meta)
