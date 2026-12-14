"""Bounded retries: fitting still requires two consecutive unchanged observations."""
import numpy as np

def stable_pair(capture,first,first_path,second,second_path,threshold=.004,retries=2):
    count=2
    for attempt in range(retries+1):
        a=np.asarray(first,dtype=float);b=np.asarray(second,dtype=float)
        if a.shape!=b.shape or not a.size or not np.all(np.isfinite(a)) or not np.all(np.isfinite(b)):raise ValueError('Invalid stability observations')
        noise=float(np.sqrt(np.mean((b-a)**2)))
        if noise<=threshold:return a,b,first_path,noise,count
        if attempt==retries:break
        first,first_path=second,second_path
        second,_,second_path=capture('baseline_stability_retry_'+str(attempt+1));count+=1
    raise ValueError('Лицо двигается слишком сильно. Открой режим фокусировки и повтори подбор.')
