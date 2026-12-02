"""Ajuste de hiperparâmetros do item2vec na etapa dev (treino -> validação). Não usa o teste.

Rodar: uv run python scripts/ajuste_item2vec.py  (~15 min). Saída: artifacts/metrics/item2vec_ajuste.csv
"""
import time, os, numpy as np, pandas as pd, scipy.sparse as sp, faiss
from gensim.models import Word2Vec
from recsys import config
from recsys.baselines import session_sequences
from recsys.embeddings.item2vec import sentences_from_sessions
from recsys.candidates import make_stage, generate, score_item_item, score_vectors, l2_rows
from recsys import metrics
P,M=config.PROCESSED_DIR,config.MODELS_DIR
L=pd.read_parquet(P/"listens.parquet"); cat=pd.read_parquet(P/"catalog_dev.parquet").track_id.to_numpy()
hist=L[L.period=="train"]; tg=pd.read_parquet(P/"targets_valid.parquet")
st=make_stage("dev", hist, cat, tg, half_life_days=7)
idx,sess=session_sequences(hist,cat); sents=sentences_from_sessions(idx,sess)
def knn(V,k=100):
    ix=faiss.IndexFlatIP(V.shape[1]); ix.add(V); D,I=ix.search(V,k+1); D,I=np.maximum(D[:,1:],0),I[:,1:]
    return sp.csr_matrix((D.ravel(),(np.repeat(np.arange(len(V)),k),I.ravel())),shape=(len(V),len(V)))
res=[]
st_c={"cooc":score_item_item(sp.load_npz(M/"cooc_dev.npz"))}
l,_=generate(st,st_c,k=200); res.append(dict(cfg="cooc",ndcg=metrics.summary(l["cooc"],st.rel_new,10)["ndcg@10"],r200=metrics.summary(l["cooc"],st.rel_new,200)["recall@200"]))
print(res[-1],flush=True)
cfgs=[dict(window=5,sample=1e-4,ns_exponent=0.75),dict(window=5,sample=1e-4,ns_exponent=-0.5),
      dict(window=10,sample=1e-5,ns_exponent=-0.5),dict(window=3,sample=1e-3,ns_exponent=0.0)]
for c in cfgs:
    t=time.time()
    m=Word2Vec(sentences=sents,vector_size=128,min_count=1,sg=1,negative=10,epochs=5,seed=42,workers=11,**c)
    V=np.zeros((len(cat),128),np.float32); V[[int(k) for k in m.wv.index_to_key]]=m.wv.vectors; V=l2_rows(V).astype(np.float32)
    G=knn(V)
    l,_=generate(st,{"mean":score_vectors(V),"knn":score_item_item(G.power(3))},k=200)
    for s in l: res.append(dict(cfg=f"{c} {s}",ndcg=metrics.summary(l[s],st.rel_new,10)["ndcg@10"],r200=metrics.summary(l[s],st.rel_new,200)["recall@200"]))
    print(f"{time.time()-t:.0f}s",res[-2:],flush=True)
pd.DataFrame(res).to_csv(config.METRICS_DIR/"item2vec_ajuste.csv",index=False)
