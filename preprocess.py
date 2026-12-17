"""Step 1 of the NLP pipeline: cleaning, tokenization, stopwords, stemming.
Written from scratch (no NLTK downloads needed)."""
import re

STOPWORDS = set("""a an the is are was were be been am do does did of to in on at for from by with
and or but if then so that this these those it its i me my we our you your can could would should
will shall may might please tell about what which who whom how any there their them they he she
his her as into than also just""".split())
# Note: words like 'when', 'where', 'much', 'many', 'not', 'no' are KEPT on purpose:
# they carry intent ("when" -> deadline, "how much" -> fee).

def clean_text(text: str) -> str:
    text = text.lower()
    text = re.sub(r"https?://\S+|www\.\S+", " ", text)      # URLs
    text = re.sub(r"[^a-z0-9%.\s]", " ", text)               # keep % and . (for 72.5%)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)          # drop dots not inside numbers
    return re.sub(r"\s+", " ", text).strip()

def tokenize(text: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?%?|[a-z]+", text)

def stem(word: str) -> str:
    """Tiny suffix-stripping stemmer (Porter-lite)."""
    if len(word) <= 3 or word[0].isdigit():
        return word
    for suf, rep in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""),
                     ("ly", ""), ("es", ""), ("s", "")):
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            return word[: len(word) - len(suf)] + rep
    return word

def preprocess(text: str, remove_stopwords=True, do_stem=True) -> list[str]:
    toks = tokenize(clean_text(text))
    if remove_stopwords:
        toks = [t for t in toks if t not in STOPWORDS]
    if do_stem:
        toks = [stem(t) for t in toks]
    return toks

def preprocess_str(text: str) -> str:
    return " ".join(preprocess(text))
