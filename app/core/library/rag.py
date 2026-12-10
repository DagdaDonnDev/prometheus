"""
RAG engine with confidence scoring and redundancy checking.
Fully offline. Searches knowledge base and injects relevant,
scored context into prompts.
"""

import os
import json
import re
from typing import List, Dict, Optional, Tuple
from pathlib import Path

from core.answers.confidence import ConfidenceScorer, RedundancyChecker, CRITICAL_DOMAINS


KNOWLEDGE_PATH = "knowledge_base"
VECTOR_DB_PATH = "memory/chroma_db"
FALLBACK_PATH = "memory/chunks_fallback.json"


# Never loaded into memory at startup. Wikipedia has its own title lookup and
# full-text search (core/library/wiki_lookup, core/library/wiki_index); reading every extracted
# article here froze the app before its window appeared.
SKIP_IN_MEMORY = {"wikipedia"}


class KnowledgeBase:
    def __init__(self):
        self.embedder        = None
        self.collection      = None
        self.ready           = False
        self.scorer          = ConfidenceScorer()
        self.redundancy      = RedundancyChecker(self.scorer)
        self._fallback_chunks: List[Dict] = []
        self._personal       = None
        self._last_scores    = {}
        self._last_raw_chunks: List[Dict] = []
        self._last_images:   List[str] = []   # image paths from last search
        self._last_sources:  List[str] = []   # "Book title, p. 12" for each passage used
        # What goes into the prompt: at most this many passages, each trimmed
        # to about this many words around the question (see trim_passage)
        self.prompt_passages = 3
        self.passage_words   = 130
        # Word search over every passage (core/library/library_index). When
        # it's up to date the chunks file isn't read into memory at all.
        from core.library.library_index import LibraryIndex
        self.index = LibraryIndex()
        if not self.index.fresh():
            self._load_fallback()

    def ensure_index(self, status_callback=None) -> bool:
        """
        Build the word index if the chunks file changed since it was built
        (run in the background by InitWorker; also after every ingest).
        Then the in-memory copy of the chunks isn't needed any more.
        """
        from core.library.library_index import CHUNKS_PATH
        if self.index.fresh():
            return True
        if not CHUNKS_PATH.exists():
            return False
        try:
            if status_callback:
                status_callback("Indexing your library for word search (once, about a minute)…")
            n = self.index.build_from_file(CHUNKS_PATH)
            if status_callback:
                status_callback(f"Library word search ready — {n:,} passages")
            self._fallback_chunks = []
            return True
        except Exception as e:
            if status_callback:
                status_callback(f"Library word search unavailable ({e})")
            return False

    def word_weights(self, text: str) -> Dict[str, float]:
        """How telling each subject word of `text` is in this library ({} without the index)."""
        if not self.index.ready():
            return {}
        from core.ai.librarian import subject_words
        return self.index.weights(subject_words(text))

    def chunks_in_domain(self, domain: str) -> List[Dict]:
        """Every passage of one folder (the Training Path's anchors)."""
        from core.library.trash import drop_hidden
        if self.index.ready():
            found = self.index.in_domain(domain)
            if found:
                return drop_hidden(found)
        return drop_hidden([c for c in self._fallback_chunks if c.get("domain") == domain])

    def _hand_written(self, chunk: Dict) -> bool:
        """A passage from one of the .md guides (not a downloaded book)."""
        key = (chunk.get("domain", ""), chunk.get("source", ""))
        cache = self.__dict__.setdefault("_guides", {})
        if key not in cache:
            cache[key] = bool(key[1]) and (Path(KNOWLEDGE_PATH) / key[0] / f"{key[1]}.md").exists()
        return cache[key]

    def on_page(self, source: str, page: int) -> List[Dict]:
        """The passages on one page of a book — what's written next to a picture."""
        from core.library.trash import drop_hidden
        if self.index.ready():
            return drop_hidden(self.index.on_page(source, page))
        return drop_hidden([c for c in self._fallback_chunks
                            if c.get("source") == source and int(c.get("page_num", 0) or 0) == int(page)])

    def _init_personal_searcher(self):
        """
        The search over documents they added themselves (Settings → Documents).
        Its vector store is only opened if there are any: opening it imported
        ChromaDB and loaded the embedder on the FIRST QUESTION of every run
        (measured: 1.7 s here before the first answer could start), usually
        for nothing. warm_personal() does it in the background at startup.
        """
        if self._personal is None:
            try:
                from ui.dialogs.doc_context import PersonalDocSearcher
                self._personal = PersonalDocSearcher()
            except Exception:
                self._personal = None
                return
        p = self._personal
        if not getattr(p, "_ready", False) and not getattr(p, "_tried", False):
            try:
                has_docs = bool(p._index.all_docs())
            except Exception:
                has_docs = False
            if has_docs:
                p._tried = True
                p.initialize()

    def warm_personal(self):
        """Startup (InitWorker, background thread): get the personal search ready."""
        self._init_personal_searcher()

    def _load_fallback(self):
        """Load pre-chunked JSON fallback for keyword search."""
        if Path(FALLBACK_PATH).exists():
            try:
                self._fallback_chunks = [
                    c for c in json.loads(Path(FALLBACK_PATH).read_text())
                    if c.get("domain") not in SKIP_IN_MEMORY
                ]
                return
            except Exception:
                pass

        # Load raw text files on the fly
        kb_path = Path(KNOWLEDGE_PATH)
        if not kb_path.exists():
            return

        for domain_dir in kb_path.iterdir():
            if not domain_dir.is_dir() or domain_dir.name in SKIP_IN_MEMORY:
                continue        # Wikipedia: hundreds of thousands of files — it has its own search
            domain = domain_dir.name

            for file_path in domain_dir.rglob("*"):
                if not file_path.is_file():
                    continue
                if file_path.suffix.lower() not in (".txt", ".md"):
                    continue
                if file_path.name == "README.md":
                    continue

                try:
                    text = file_path.read_text(encoding="utf-8", errors="replace")
                    if len(text.strip()) < 100:
                        continue

                    source = file_path.stem.replace(" ", "_").lower()
                    chunks = self._chunk_text(text, source, domain)
                    self._fallback_chunks.extend(chunks)
                except Exception:
                    pass

    def _chunk_text(
        self, text: str, source: str, domain: str,
        chunk_size: int = 400, overlap: int = 50
    ) -> List[Dict]:
        """Split text into overlapping chunks."""
        import re
        text = re.sub(r'\s+', ' ', text).strip()
        words = text.split()
        chunks = []
        step = chunk_size - overlap

        for i in range(0, len(words), step):
            chunk_words = words[i:i + chunk_size]
            if len(chunk_words) < 20:
                continue
            chunks.append({
                "id": f"{domain}_{source}_{i}",
                "content": " ".join(chunk_words),
                "source": source,
                "domain": domain
            })
        return chunks

    def initialize_vector_db(self, status_callback=None):
        """Initialize ChromaDB and sentence-transformers after UI shown."""
        try:
            if status_callback:
                status_callback("Loading embedding model...")

            from core.ai.embedder import get_embedder
            import chromadb

            self.embedder = get_embedder()   # shared, offline once downloaded

            client = chromadb.PersistentClient(path=VECTOR_DB_PATH)
            self.collection = client.get_or_create_collection(
                name="prometheus_knowledge",
                metadata={"hnsw:space": "cosine"}
            )

            count = self.collection.count()
            if status_callback:
                status_callback(f"Knowledge base ready — {count} chunks indexed.")

            self.ready = True

        except ImportError:
            if status_callback:
                status_callback(
                    "Vector search unavailable — using keyword search. "
                    "Run: pip install sentence-transformers chromadb"
                )
            self.ready = False
        except Exception as e:
            if status_callback:
                status_callback(f"Knowledge base: using keyword fallback ({e})")
            self.ready = False

    def search(
        self,
        query: str,
        domains: Optional[List[str]] = None,
        n_results: int = 3,
        routing_plan=None,   # RoutingPlan from IntentRouter
    ) -> Tuple[str, str]:
        """
        Tiered search with source precedence hierarchy:
          Tier 1: Tab-specific domain KB  (searched first, trusted most)
          Tier 2: General survival KBs    (cross-domain, lower priority)
          Tier 3: Wikipedia               (broad, lowest confidence)

        Returns (formatted_context, confidence_note) tuple.
        """
        if routing_plan is not None:
            return self._tiered_search(query, routing_plan)

        # Legacy path — used when no routing plan provided
        primary_domain = domains[0] if domains else "general"
        is_critical = self.redundancy.is_critical(primary_domain, query)
        fetch_n = n_results * 2 if is_critical else n_results

        if self.ready and self.collection and self.collection.count() > 0:
            raw_results = self._vector_search(query, domains, fetch_n)
        else:
            raw_results = self._keyword_search(query, domains, fetch_n)

        self._init_personal_searcher()
        if self._personal:
            personal_results = self._personal.search(query, n=2)
            if personal_results:
                raw_results = personal_results + raw_results

        return self._score_and_format(query, raw_results, is_critical, n_results)

    def _tiered_search(self, query: str, plan) -> Tuple[str, str]:
        """
        Execute tiered search in priority order.
        Tier 1 results take precedence. Lower tiers fill gaps.
        Hard domain isolation — no bleed between tiers unless plan allows.
        """
        all_results = []
        tier_results = {}

        # ── Tier 1: Primary domain sources ────────────────────────────────
        if plan.tier1_domains:
            t1 = self._search_domains(query, plan.tier1_domains, plan.n_tier1)
            tier_results["tier1"] = t1
            all_results.extend(t1)

        # ── Tier 2: General survival cross-domain ─────────────────────────
        # Only search tier 2 if:
        #   - Not strict isolation, OR
        #   - Tier 1 returned insufficient results
        t1_count = len(tier_results.get("tier1", []))
        tier2_needed = (
            not plan.is_strict or
            t1_count < 2  # always try tier 2 if tier 1 is thin
        )

        if tier2_needed and plan.tier2_domains:
            t2 = self._search_domains(query, plan.tier2_domains, plan.n_tier2)
            # Deduplicate vs tier 1
            t2 = [r for r in t2 if r["content"] not in
                  {x["content"] for x in all_results}]
            tier_results["tier2"] = t2
            all_results.extend(t2)

        # ── Tier 3: Wikipedia ──────────────────────────────────────────────
        # Only if not strict AND tier 1+2 are still thin
        t1t2_count = len(all_results)
        tier3_needed = (
            not plan.is_strict and
            plan.n_tier3 > 0 and
            t1t2_count < plan.n_tier1 and
            plan.tier3_domains
        )

        if tier3_needed:
            t3 = self._search_domains(query, plan.tier3_domains, plan.n_tier3)
            t3 = [r for r in t3 if r["content"] not in
                  {x["content"] for x in all_results}]
            tier_results["tier3"] = t3
            all_results.extend(t3)

        # ── Personal docs always included ─────────────────────────────────
        self._init_personal_searcher()
        if self._personal:
            personal = self._personal.search(query, n=2)
            if personal:
                all_results = personal + all_results

        # ── Your Obsidian notes (not for strict/medical questions) ────────
        # Ranked with the tab's own shelf (tier 1): they're about your situation
        if not getattr(plan, "is_strict", False) and "medical" not in (plan.tier1_domains or []):
            from core.library.obsidian import search_notes
            try:
                notes = search_notes(query, n=2)
            except Exception:
                notes = []
            if notes:
                all_results = notes + all_results
                tier_results.setdefault("tier1", []).extend(notes)

        is_critical = self.redundancy.is_critical(
            plan.tier1_domains[0] if plan.tier1_domains else "general",
            query
        )

        # Tag each result with its tier for display
        tier_map = {}
        for tier, results in tier_results.items():
            for r in results:
                tier_map[r["content"][:50]] = tier

        return self._score_and_format(
            query, all_results, is_critical,
            plan.n_tier1 + plan.n_tier2 + plan.n_tier3,
            tier_map=tier_map,
        )

    def _search_domains(
        self, query: str, domains: List[str], n: int
    ) -> List[Dict]:
        """Search a specific list of domains."""
        if not domains:
            return []

        # Step 1: by meaning (ChromaDB) and by words (library index), a wider
        # net than needed; Step 2: merged by rank — a passage high in both
        # comes first. Meaning search alone only read each passage's first
        # ~190 words and missed exact names.
        from core.library.library_index import fuse
        from core.ai.librarian import from_heading
        wide = max(n * 4, 12)
        by_meaning = (self._vector_search(query, domains, wide)
                      if self.ready and self.collection and self.collection.count() > 0 else [])
        by_words = self._keyword_search(query, domains, wide)
        # Step 3: a passage with a heading on the subject ("## Finding North")
        # moves up before the list is cut — by word counts alone it came 9th
        # for "find north", under a list of mountain ranges ("North-South" ×12)
        merged = fuse(by_meaning, by_words)
        for r in merged:
            if from_heading(r.get("content", ""), query, 1):
                r["relevance"] = min(1.0, float(r.get("relevance", 0)) + 0.3)
        merged.sort(key=lambda r: -float(r.get("relevance", 0)))
        return merged[:n]

    def _score_and_format(
        self,
        query: str,
        raw_results: List[Dict],
        is_critical: bool,
        n_results: int,
        tier_map: Optional[Dict] = None,
    ) -> Tuple[str, str]:
        """Score results, cache metadata, format for prompt."""
        if not raw_results:
            self._last_scores = {
                "top_score": 0,
                "sources_found": 0,
                "conflict": False,
                "has_sources": False,
            }
            self._last_images = []
            self._last_sources = []
            return (
                "",
                "NO SOURCES FOUND: No relevant knowledge retrieved for this query. "
                "You must acknowledge this explicitly and not fill the gap with "
                "training knowledge in strict domains."
            )

        # Score each result
        scored = []
        for r in raw_results:
            conf = self.scorer.score_chunk(r["content"], r["source"], r.get("domain", ""))
            tier = "tier2"
            if tier_map:
                key  = r["content"][:50]
                tier = tier_map.get(key, "tier2")
                if tier == "tier1":
                    conf["score"] = min(100, conf["score"] + 15)
                elif tier == "tier3":
                    conf["score"] = max(0, conf["score"] - 10)
            if r.get("title_hit"):              # an Obsidian note named after the question
                conf["score"] = max(conf["score"], 92)   # above even the best-graded book
            scored.append({**r, "confidence": conf, "_tier": tier})

        # Sort: tier1 boosted scores first, then move passages that mostly
        # repeat one already ahead of them to the back — three overlapping
        # stretches of one book made the model say the same thing three times
        # Asked for a picture ("what does hemlock look like")? Passages that
        # come with a figure go first
        # Ranked by how well each passage MATCHES the question — its share of
        # the question's subject words, and its search rank — with the book's
        # reliability grade only as a tie-breaker. Sorting by the grade alone
        # let a well-graded manual push out the passage that answered it.
        from core.library.figures import wants_picture
        from core.ai.librarian import from_heading, weighted_share
        picture = wants_picture(query)
        weights = self.word_weights(query)
        for r in scored:
            share = weighted_share(query, r.get("content", ""), weights)
            # The hand-written guides (knowledge_base/<folder>/*.md) were written
            # for exactly these questions: a small lead over old textbooks (the
            # bench's "find north" went to a nautical-astronomy textbook)
            guide = 0.08 if self._hand_written(r) else 0.0
            # A section whose heading names it ("## Finding North") beats a
            # passage that only says the word a lot — a list of mountain
            # ranges, "North-South" a dozen times, won "find north"
            headed = 0.15 if from_heading(r.get("content", ""), query, 1) else 0.0
            r["match"] = round(0.55 * share + 0.35 * float(r.get("relevance", 0.5))
                               + 0.10 * r["confidence"]["score"] / 100 + guide + headed, 3)
        scored.sort(key=lambda x: (picture and bool(x.get("image_path")), x["match"]), reverse=True)
        distinct = self._diverse(scored)

        # Redundancy check
        redundancy_met, redundancy_note = self.redundancy.redundancy_met(scored)
        confidence_note = self.scorer.build_confidence_note(scored, is_critical)

        if is_critical and not redundancy_met:
            confidence_note += f" {redundancy_note}"

        # Cache for decision gate
        scores = [r["confidence"]["score"] for r in scored]
        sources = set(r.get("source", "") for r in scored)
        conflict = (
            scored[0]["confidence"]["score"] - scored[-1]["confidence"]["score"] > 30
            if len(scored) > 1 else False
        )
        self._last_scores = {
            "top_score":     max(scores) if scores else 0,
            "sources_found": len(sources),
            "conflict":      conflict,
            "has_sources":   True,
        }
        self._last_raw_chunks = scored
        # The passages actually put in the prompt: their sources and page images
        used = distinct[:min(n_results, self.prompt_passages)]
        self._last_used_chunks = used
        self._last_images = list(dict.fromkeys(
            r["image_path"] for r in used if r.get("image_path")
        ))
        self._last_sources = list(dict.fromkeys(
            self.scorer._source_label(r.get("source", ""), r.get("domain", ""))
            + (f", p. {r['page_num']}" if r.get("page_num") else "")
            for r in used
        ))

        context = self.scorer.format_for_prompt(
            used,
            query=query, max_words=self.passage_words,
        )
        return context, confidence_note

    @staticmethod
    def _diverse(chunks: List[Dict], overlap: float = 0.5) -> List[Dict]:
        """
        The passages worth reading, best first: one that shares more than
        `overlap` of its word pairs with a passage ahead of it is left out.
        """
        def pairs(text: str):
            w = text.lower().split()
            return {(a, b) for a, b in zip(w, w[1:])}
        kept, seen = [], []
        for c in chunks:
            ps = pairs(c.get("content", ""))
            if ps and any(len(ps & s) / min(len(ps), len(s)) > overlap for s in seen if s):
                continue
            kept.append(c)
            seen.append(ps)
        return kept

    def get_last_scores(self) -> dict:
        return self._last_scores

    def get_last_sources(self) -> List[str]:
        """Readable source names (with page) behind the last answer."""
        return self._last_sources

    def get_last_images(self) -> List[str]:
        """Return image paths from the most recent search."""
        return self._last_images

    def _vector_search(
        self,
        query: str,
        domains: Optional[List[str]],
        n: int
    ) -> List[Dict]:
        try:
            query_embedding = self.embedder.encode([query]).tolist()
            where = {"domain": {"$in": domains}} if domains else None
            count = self.collection.count()

            results = self.collection.query(
                query_embeddings=query_embedding,
                n_results=min(n, count),
                where=where,
                include=["documents", "metadatas"]
            )

            if not results or not results["documents"]:
                return self._keyword_search(query, domains, n)

            chunks = []
            for doc, meta in zip(
                results["documents"][0],
                results["metadatas"][0]
            ):
                chunk = {
                    "content": doc,
                    "source": meta.get("source", "unknown"),
                    "domain": meta.get("domain", "general"),
                    "page_num": meta.get("page_num", 0),
                }
                # Resolve image path if available
                img = self._resolve_image(chunk)
                if img:
                    chunk["image_path"] = str(img)
                chunks.append(chunk)
            from core.library.trash import drop_hidden   # books in the Library's Trash
            return drop_hidden(chunks)

        except Exception:
            return self._keyword_search(query, domains, n)

    def _resolve_image(self, chunk: Dict) -> Optional[Path]:
        """
        Look up the page image for a chunk.
        Returns Path if image exists, None otherwise.
        """
        page_num = chunk.get("page_num", 0)
        if not page_num:
            return None

        domain = chunk.get("domain", "")
        source = chunk.get("source", "")

        # Ingest saves every page as a picture; show one only if that page
        # (or, when the text points to a figure, the page beside it) really
        # has a figure — not a photo of more text (core/library/figures)
        from core.library.figures import figure_pages
        pages = figure_pages(domain, source)
        if pages is not None:
            mentions = re.search(r"\b(fig\.?|figure|plate|illustration|diagram)\b",
                                 chunk.get("content", ""), re.I)
            choices = [page_num] + ([page_num + 1, page_num - 1] if mentions else [])
            page_num = next((n for n in choices if n in pages), 0)
            if not page_num:
                return None
        img_path = (
            Path("knowledge_base") / domain / "_images" /
            f"{source}_p{page_num:03d}.jpg"
        )
        return img_path if img_path.exists() else None

    def search_library(self, query: str, n: int = 30) -> List[Dict]:
        """
        Passages from every book folder (not Wikipedia — it has its own
        search) for the Library section: by meaning when ChromaDB is set up,
        by words otherwise.
        """
        from core.library.library_index import fuse
        by_meaning = []
        if self.ready and self.collection and self.collection.count() > 0:
            try:
                emb = self.embedder.encode([query]).tolist()
                res = self.collection.query(
                    query_embeddings=emb, n_results=min(n, self.collection.count()),
                    where={"domain": {"$nin": sorted(SKIP_IN_MEMORY)}},
                    include=["documents", "metadatas"])
                by_meaning = [{"content": doc, "source": meta.get("source", "unknown"),
                               "domain": meta.get("domain", "general"), "page_num": meta.get("page_num", 0)}
                              for doc, meta in zip(res["documents"][0], res["metadatas"][0])]
            except Exception:
                pass
        from core.library.trash import drop_hidden
        return fuse(drop_hidden(by_meaning), self._keyword_search(query, None, n))[:n]

    def _keyword_search(
        self,
        query: str,
        domains: Optional[List[str]],
        n: int
    ) -> List[Dict]:
        """Keyword search: the word index when it's built, else a scan of the loaded chunks.
        Books in the Library's Trash are left out (core/library/trash)."""
        from core.library.trash import drop_hidden
        if self.index.ready():
            results = []
            for r in self.index.search(query, domains, n):
                r.pop("bm25", None)
                img = self._resolve_image(r)
                if img:
                    r["image_path"] = str(img)
                results.append(r)
            return drop_hidden(results)
        query_words = set(query.lower().split())
        scored: List[Tuple[float, Dict]] = []

        search_chunks = drop_hidden(self._fallback_chunks)
        if domains:
            search_chunks = [
                c for c in self._fallback_chunks
                if c.get("domain") in domains
            ]

        # Words without their punctuation, and their first five letters
        # ("plants" finds "plant," — split() on spaces missed both)
        query_words |= set(re.findall(r"[a-z0-9']+", query.lower()))
        query_stems = {w[:5] for w in query_words if len(w) >= 5}
        for chunk in search_chunks:
            raw_words = chunk["content"].lower().split()
            content_words = set(raw_words) | set(re.findall(r"[a-z0-9']+", chunk["content"].lower()))
            score = len(query_words & content_words)
            if query_stems:
                score += 0.5 * len(query_stems & {w[:5] for w in content_words if len(w) >= 5} - {
                    w[:5] for w in query_words & content_words if len(w) >= 5})
            if query.lower() in chunk["content"].lower():
                score += 10
            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda x: x[0], reverse=True)

        results = []
        for _, chunk in scored[:n]:
            r = {
                "content": chunk["content"],
                "source": chunk.get("source", "unknown"),
                "domain": chunk.get("domain", "general"),
                "page_num": chunk.get("page_num", 0),
            }
            img = self._resolve_image(r)   # page images work without ChromaDB too
            if img:
                r["image_path"] = str(img)
            results.append(r)
        return results
