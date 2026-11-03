"""在单条、少量切片中仍保留真实词项命中的 BM25。"""
import math

from rank_bm25 import BM25Okapi


class PositiveBM25Okapi(BM25Okapi):
    """使用正 IDF，避免高频词在小语料中被零分过滤。"""

    def _calc_idf(self, document_frequencies):
        for word, frequency in document_frequencies.items():
            self.idf[word] = math.log1p(
                (self.corpus_size - frequency + 0.5) / (frequency + 0.5)
            )
        self.average_idf = (
            sum(self.idf.values()) / len(self.idf) if self.idf else 0.0
        )
