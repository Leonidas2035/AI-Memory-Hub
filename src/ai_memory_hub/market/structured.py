from __future__ import annotations
import hashlib, json, math, urllib.parse, urllib.request
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
import pyarrow as pa
import pyarrow.parquet as pq
from ai_memory_hub.models.records import Candle, CandleBatch, FeatureDefinition, FeatureSet, MarketDatasetManifest, ValidationError, now_date
from ai_memory_hub.service import MemoryService

INTERVAL_MS={"1m":60000,"3m":180000,"5m":300000,"15m":900000,"30m":1800000,"1h":3600000,"2h":7200000,"4h":14400000,"6h":21600000,"8h":28800000,"12h":43200000,"1d":86400000,"3d":259200000,"1w":604800000}
def utcnow(): return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
def validate_candles(candles: list[Candle]) -> None:
    seen=set(); previous=-1
    for c in candles:
        if not c.symbol or not c.provider or c.volume < 0 or c.high < max(c.open,c.close,c.low) or c.low > min(c.open,c.close,c.high): raise ValidationError("invalid candle")
        if c.open_time in seen or c.open_time <= previous: raise ValidationError("duplicate or unordered candle open_time")
        if c.interval in INTERVAL_MS and c.open_time % INTERVAL_MS[c.interval]: raise ValidationError("unaligned candle timestamp")
        seen.add(c.open_time); previous=c.open_time
def detect_gaps(candles:list[Candle])->list[tuple[int,int]]:
    if not candles or candles[0].interval not in INTERVAL_MS:return []
    step=INTERVAL_MS[candles[0].interval]; return [(a.open_time,b.open_time) for a,b in zip(candles,candles[1:]) if b.open_time-a.open_time!=step]

class BinanceMarketDataProvider:
    """Public spot klines only; no account, order, or authenticated endpoints."""
    def __init__(self, base_url="https://api.binance.com", timeout=10): self.base_url=base_url.rstrip("/"); self.timeout=timeout
    def provider_info(self): return {"provider":"Binance","market":"spot","capabilities":["STRUCTURED_OHLCV","HISTORICAL_DATA"],"authenticated":False}
    def health(self):
        try: urllib.request.urlopen(self.base_url+"/api/v3/ping",timeout=self.timeout).read(); return {"status":"AVAILABLE"}
        except Exception as exc: return {"status":"UNAVAILABLE","error":str(exc)}
    def get_candles(self,symbol,interval,start=None,end=None,limit=500)->CandleBatch:
        if interval not in INTERVAL_MS or not symbol: raise ValidationError("invalid symbol or interval")
        params={"symbol":symbol,"interval":interval,"limit":min(int(limit or 500),1000)}
        if start is not None: params["startTime"]=int(start)
        if end is not None: params["endTime"]=int(end)
        url=self.base_url+"/api/v3/klines?"+urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(url,timeout=self.timeout) as r: rows=json.loads(r.read())
        except Exception as exc: raise RuntimeError(f"Binance public request failed: {exc}") from exc
        if not isinstance(rows,list): raise ValidationError("malformed Binance response")
        received=utcnow(); candles=[]
        for row in rows:
            if not isinstance(row,list) or len(row)<11: raise ValidationError("malformed Binance kline")
            candles.append(Candle(symbol,"spot",interval,int(row[0]),int(row[6]),Decimal(row[1]),Decimal(row[2]),Decimal(row[3]),Decimal(row[4]),Decimal(row[5]),Decimal(row[7]),int(row[8]),Decimal(row[9]),Decimal(row[10]),"Binance",received))
        validate_candles(candles)
        return CandleBatch("Binance",symbol,"spot",interval,start,end,tuple(candles),{"endpoint":"/api/v3/klines","parameters":params},hashlib.sha256(url.encode()).hexdigest()[:16],received)

class ParquetMarketStore:
    def __init__(self, root:Path): self.root=root
    def _path(self,c:Candle): return self.root/c.provider.lower()/c.market/c.symbol/c.interval/f"{c.open_time}-{c.close_time}.parquet"
    def append_candles(self,batch:CandleBatch)->str:
        candles=list(batch.candles); validate_candles(candles)
        path=self._path(candles[0]); path.parent.mkdir(parents=True,exist_ok=True)
        existing=self.read_candles(batch.provider,batch.market,batch.symbol,batch.interval) if path.parent.exists() else []
        merged={c.open_time:c for c in existing}; merged.update({c.open_time:c for c in candles}); values=[merged[k] for k in sorted(merged)]
        table=pa.table({k:[str(getattr(c,k)) if isinstance(getattr(c,k),Decimal) else getattr(c,k) for c in values] for k in Candle.__dataclass_fields__})
        target=path.parent/"candles.parquet"; pq.write_table(table,target); return str(target.relative_to(self.root.parent))
    def read_candles(self,provider,market,symbol,interval)->list[Candle]:
        path=self.root/provider.lower()/market/symbol/interval/"candles.parquet"
        if not path.exists(): return []
        rows=pq.read_table(path).to_pylist(); dec={"open","high","low","close","volume","quote_volume","taker_buy_base_volume","taker_buy_quote_volume"}
        return [Candle(**{k:(Decimal(v) if k in dec and v is not None else v) for k,v in row.items()}) for row in rows]
    def available_range(self,*args):
        c=self.read_candles(*args); return (c[0].open_time,c[-1].open_time) if c else None
    def has_range(self,*args,start,end):
        r=self.available_range(*args); return bool(r and r[0]<=start and r[1]>=end)
    def validate_dataset(self,*args):
        c=self.read_candles(*args); validate_candles(c); return {"candle_count":len(c),"gaps":detect_gaps(c)}

def feature_values(candles:list[Candle], definitions:list[FeatureDefinition])->dict[str,list[float|None]]:
    validate_candles(candles); closes=[float(c.close) for c in candles]; highs=[float(c.high) for c in candles]; lows=[float(c.low) for c in candles]; volumes=[float(c.volume) for c in candles]; out={}
    def sma(x,n): return [None if i+1<n else sum(x[i-n+1:i+1])/n for i in range(len(x))]
    def ema(x,n):
        a=2/(n+1); y=[]
        for i,v in enumerate(x): y.append(v if i==0 else a*v+(1-a)*y[-1])
        return [None if i+1<n else y[i] for i in range(len(x))]
    for d in definitions:
        n=int(d.parameters.get("period",14)); name=f"{d.name}:{d.version}"
        if d.name=="SMA": out[name]=sma(closes,n)
        elif d.name=="EMA": out[name]=ema(closes,n)
        elif d.name=="returns": out[name]=[None]+[closes[i]/closes[i-1]-1 for i in range(1,len(closes))]
        elif d.name=="log_returns": out[name]=[None]+[math.log(closes[i]/closes[i-1]) for i in range(1,len(closes))]
        elif d.name=="rolling_volatility": out[name]=[None if i<n else math.sqrt(sum(v*v for v in [math.log(closes[j]/closes[j-1]) for j in range(i-n+1,i+1)])/n) for i in range(len(closes))]
        elif d.name=="RSI":
            vals=[]
            for i in range(len(closes)):
                if i<n: vals.append(None); continue
                dif=[closes[j]-closes[j-1] for j in range(i-n+1,i+1)]; gain=sum(max(x,0) for x in dif)/n; loss=sum(max(-x,0) for x in dif)/n; vals.append(100 if loss==0 else 100-100/(1+gain/loss))
            out[name]=vals
        elif d.name=="ATR": out[name]=sma([highs[i]-lows[i] if i==0 else max(highs[i]-lows[i],abs(highs[i]-closes[i-1]),abs(lows[i]-closes[i-1])) for i in range(len(closes))],n)
        elif d.name=="volume_SMA": out[name]=sma(volumes,n)
        elif d.name=="volume_ratio":
            b=sma(volumes,n); out[name]=[None if b[i] in (None,0) else volumes[i]/b[i] for i in range(len(volumes))]
        elif d.name=="MACD":
            fast=ema(closes,int(d.parameters.get("fast",12))); slow=ema(closes,int(d.parameters.get("slow",26))); out[name]=[None if fast[i] is None or slow[i] is None else fast[i]-slow[i] for i in range(len(closes))]
        elif d.name=="BOLL":
            base=sma(closes,n); out[name]=[None if base[i] is None else base[i] for i in range(len(closes))]
        else: raise ValidationError("unsupported feature")
    return out

class QuantEvidenceService:
    def __init__(self,memory:MemoryService,store:ParquetMarketStore): self.memory,self.store=memory,store
    def _id(self,p): return f"{p}-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{len(list((self.memory.settings.vault_path/'memory/research').rglob('*.md')))+1:03d}"
    def dataset_manifest_create(self,batch:CandleBatch,path:str)->dict[str,Any]:
        cs=list(batch.candles); gaps=detect_gaps(cs); ident=self._id("DATA"); meta={"id":ident,"type":"research","created":now_date(),"updated":now_date(),"source_type":"provider","source_agent":"binance","source_reference":batch.request_id,"author":"codex","confidence":1,"verification_status":"verified","project":"TradingResearch","research_type":"market_dataset","provider":batch.provider,"symbol":batch.symbol,"market":batch.market,"timeframe":batch.interval,"tags":["dataset",batch.symbol]}
        return self.memory.create(f"memory/research/datasets/{ident.lower()}.md",meta,f"{batch.provider} {batch.symbol} {batch.interval} dataset",f"# Dataset\n\n- Storage: {path}\n- Candles: {len(cs)}\n- Range: {cs[0].open_time} to {cs[-1].open_time}\n- Gaps: {len(gaps)}\n- Raw candles remain in Parquet, never LLM context.")
    def feature_set_create(self,dataset_id:str,definitions:list[FeatureDefinition])->dict[str,Any]:
        ds=self.memory.get(dataset_id)
        if not ds: raise ValidationError("dataset not found")
        ident=self._id("FEAT"); payload=[asdict(d) for d in definitions]; digest=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()[:16]
        meta={"id":ident,"type":"research","created":now_date(),"updated":now_date(),"source_type":"deterministic","source_agent":"codex","source_reference":dataset_id,"author":"codex","confidence":1,"verification_status":"verified","project":"TradingResearch","research_type":"feature_set","dataset_id":dataset_id,"parameters_hash":digest,"code_version":"v1","tags":["feature-set"]}
        return self.memory.create(f"memory/research/features/{ident.lower()}.md",meta,"Deterministic feature set", "# Features\n\n```json\n"+json.dumps(payload,indent=2)+"\n```\n\n# Provenance\n\nDataset: "+dataset_id)
    def backtest_evidence_create(self,hypothesis_id,dataset_id,feature_set_id,strategy_name,strategy_version,parameters,results,fees,slippage_model,source_system="reference",source_commit=None)->dict[str,Any]:
        hyp=self.memory.get(hypothesis_id)
        if not hyp: raise ValidationError("hypothesis not found")
        if fees is None: raise ValidationError("fees are required")
        ident=self._id("BT"); meta={"id":ident,"type":"research","created":now_date(),"updated":now_date(),"source_type":"backtest","source_agent":"codex","source_reference":source_system,"author":"codex","confidence":1,"verification_status":"verified","project":hyp["metadata"]["project"],"research_type":"backtest_evidence","hypothesis_id":hypothesis_id,"dataset_id":dataset_id,"feature_set_id":feature_set_id,"strategy_name":strategy_name,"strategy_version":strategy_version,"parameters":parameters,"fees":fees,"slippage_model":slippage_model,"source_commit":source_commit,"status":"BACKTESTED","tags":["backtest-evidence"]}
        record=self.memory.create(f"memory/research/backtests/{ident.lower()}.md",meta,"Backtest evidence: "+strategy_name,"# Results\n\n```json\n"+json.dumps(results,indent=2)+"\n```\n\n# Assumptions\n\n- Fees: "+str(fees)+"\n- Slippage: "+str(slippage_model)+"\n\n# Provenance\n\nDataset: "+dataset_id+"\nFeature set: "+feature_set_id)
        self.memory.update(hypothesis_id,metadata={"status":"BACKTESTED","evidence":list(hyp["metadata"].get("evidence",[]))+[ident]})
        return record
    def run_reference(self,hypothesis_id,dataset_id,feature_set_id,strategy,parameters,assumptions):
        ds=self.memory.get(dataset_id); fs=self.memory.get(feature_set_id)
        if not ds or not fs or fs["metadata"].get("dataset_id")!=dataset_id: raise ValidationError("dataset or feature set mismatch")
        meta=ds["metadata"]; candles=self.store.read_candles(meta["provider"],meta["market"],meta["symbol"],meta["timeframe"])
        result=BacktestRunner().run(candles,strategy,parameters,assumptions)
        return self.backtest_evidence_create(hypothesis_id,dataset_id,feature_set_id,strategy,"v1",parameters,result,{"fee_bps":assumptions["fee_bps"]},{"fixed_bps":assumptions["slippage_bps"]})

class BacktestRunner:
    """Registered reference strategy only: close-T signal, open-(T+1) execution."""
    STRATEGIES={"reference_ema_cross_v1"}
    def run(self,candles:list[Candle],strategy:str,parameters:dict[str,Any],assumptions:dict[str,Any])->dict[str,Any]:
        if strategy not in self.STRATEGIES: raise ValidationError("unknown strategy")
        validate_candles(candles)
        capital=float(assumptions.get("initial_capital",0)); fee=float(assumptions.get("fee_bps",-1)); slip=float(assumptions.get("slippage_bps",-1))
        if capital<=0 or fee<0 or slip<0: raise ValidationError("positive capital and non-negative explicit fees/slippage required")
        fast,slow=int(parameters.get("fast",20)),int(parameters.get("slow",50))
        if len(candles)<=slow+1: raise ValidationError("insufficient warmup")
        closes=[float(c.close) for c in candles]; opens=[float(c.open) for c in candles]
        def ema(n):
            a=2/(n+1); out=[]
            for x in closes: out.append(x if not out else a*x+(1-a)*out[-1])
            return out
        f,s=ema(fast),ema(slow); pos=None; trades=[]; equity=[capital]
        for t in range(slow, len(candles)-1):
            up=f[t-1]<=s[t-1] and f[t]>s[t]; down=f[t-1]>=s[t-1] and f[t]<s[t]
            px=opens[t+1]
            if up and pos is None:
                entry=px*(1+slip/10000); units=capital/(entry*(1+fee/10000)); pos=(t+1,entry,units); capital-=units*entry*fee/10000
            elif down and pos:
                ti,entry,units=pos; exit=px*(1-slip/10000); gross=units*(exit-entry); costs=units*(entry+exit)*fee/10000; net=gross-costs; capital+=units*exit*(1-fee/10000); trades.append({"entry_time":candles[ti].open_time,"entry_price":entry,"exit_time":candles[t+1].open_time,"exit_price":exit,"gross_pnl":gross,"fees":costs,"net_pnl":net}); pos=None
            equity.append(capital if not pos else capital+pos[2]*closes[t])
        if pos: # no fabricated final trade; retain marked equity only
            equity.append(capital+pos[2]*closes[-1])
        wins=sum(x["net_pnl"]>0 for x in trades); losses=sum(x["net_pnl"]<0 for x in trades); grosswin=sum(max(x["net_pnl"],0) for x in trades); grossloss=-sum(min(x["net_pnl"],0) for x in trades); peak=max(equity[0],1); dd=0
        for x in equity: peak=max(peak,x); dd=max(dd,(peak-x)/peak)
        return {"trade_count":len(trades),"winning_trades":wins,"losing_trades":losses,"win_rate":wins/len(trades) if trades else 0,"gross_return":sum(x["gross_pnl"] for x in trades)/float(assumptions["initial_capital"]),"net_return":(capital-float(assumptions["initial_capital"]))/float(assumptions["initial_capital"]),"max_drawdown":dd,"profit_factor":grosswin/grossloss if grossloss else None,"initial_capital":float(assumptions["initial_capital"]),"final_capital":capital,"trades":trades,"execution_model":"signal at close T; execution at open T+1"}
