import random

import pytest

from conftest import make_sessions
from musicrec.models.als import ImplicitALS
from musicrec.models.item2vec import Item2Vec


@pytest.fixture(scope="module")
def two_clusters():
    rng = random.Random(0)
    a = [f"a{i}" for i in range(10)]
    b = [f"b{i}" for i in range(10)]
    return make_sessions([rng.sample(a, 6) for _ in range(50)] + [rng.sample(b, 6) for _ in range(50)])


MODELS = [
    lambda: ImplicitALS(factors=8, iterations=15),
    lambda: Item2Vec(vector_size=16, epochs=30, sample=0),  # 20-track toy vocab: downsampling would drop most words
]


def fitted(make, sessions):
    m = make()
    m.fit(sessions)
    return m


@pytest.mark.parametrize("make", MODELS)
def test_recommends_from_the_seed_cluster(make, two_clusters):
    recs = fitted(make, two_clusters).recommend(["a0", "a1"], k=10)
    assert sum(t.startswith("a") for t in recs[:8]) == 8
    assert not {"a0", "a1"} & set(recs)


@pytest.mark.parametrize("make", MODELS)
def test_same_seed_same_output(make, two_clusters):
    assert fitted(make, two_clusters).recommend(["b3"]) == fitted(make, two_clusters).recommend(["b3"])


@pytest.mark.parametrize("make", MODELS)
def test_unknown_seeds_fall_back_to_popularity(make, two_clusters):
    m = fitted(make, two_clusters)
    assert not m.knows("zzz")
    assert m.recommend(["zzz"], k=5) == m.popular.recommend(["zzz"], k=5)
