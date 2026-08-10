from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import asyncio
import pytest
from ai_memory_hub.config import Settings
from ai_memory_hub.models.records import Candle, FeatureDefinition, ValidationError
from ai_memory_hub.market.structured import CandleBatch, ParquetMarketStore, QuantEvidenceService, BacktestRunner, detect_gaps, feature_values, validate_candles
from ai_memory_hub.service import MemoryService
from ai_memory_hub.market_research import MarketResearchService
from ai_memory_hub.mcp.server import create_server

def candles(n=40):
    return [Candle("BTCUSDT","spot","1h",i*3600000,(i+1)*3600000-1,Decimal(str(100+i)),Decimal(str(101+i)),Decimal(str(99+i)),Decimal(str(100+i)),Decimal("10"),provider="Fixture",received_at="now") for i in range(n)]
def batch():
    c=candles(); return CandleBatch("Fixture","BTCUSDT","spot","1h",c[0].open_time,c[-1].open_time,tuple(c),{},"fixture","now")
def test_candle_validation_and_gaps():
    validate_candles(candles()); assert detect_gaps(candles()[:2]+candles()[3:4]) == [(3600000,10800000)]
    bad=candles(); bad[0]=Candle(**{**bad[0].__dict__,"high":Decimal("1")})
    with pytest.raises(ValidationError): validate_candles(bad)
def test_parquet_roundtrip_dedup_features(tmp_path):
    store=ParquetMarketStore(tmp_path/"data/market"); p=store.append_candles(batch()); store.append_candles(batch()); read=store.read_candles("Fixture","spot","BTCUSDT","1h")
    assert len(read)==40 and read[0].close==Decimal("100") and store.validate_dataset("Fixture","spot","BTCUSDT","1h")["gaps"]==[]
    values=feature_values(read,[FeatureDefinition("SMA","v1",{"period":3},"close",3,"test"),FeatureDefinition("EMA","v1",{"period":3},"close",3,"test"),FeatureDefinition("RSI","v1",{"period":3},"close",3,"test"),FeatureDefinition("MACD","v1",{},"close",26,"test"),FeatureDefinition("ATR","v1",{"period":3},"ohlc",3,"test")])
    assert values["SMA:v1"][2]==101 and values["SMA:v1"][1] is None and len(values["EMA:v1"])==40
def test_e2e_dataset_feature_hypothesis_evidence_context(tmp_path):
    mem=MemoryService(Settings(tmp_path,tmp_path/".runtime/index/db.sqlite3")); store=ParquetMarketStore(tmp_path/"data/market"); q=QuantEvidenceService(mem,store); b=batch(); path=store.append_candles(b); dataset=q.dataset_manifest_create(b,path); fs=q.feature_set_create(dataset["id"],[FeatureDefinition("EMA","v1",{"period":3},"close",3,"test")])
    mr=MarketResearchService(mem); obs=mr.market_observation_create(provider="Fixture",symbol="BTCUSDT",market="spot",timeframe="1h",observed_at="now",provider_status="AVAILABLE",market_context={"source":"test_fixture"}); research=mr.market_research_create(observation_id=obs["id"],objective="fixture",project="TradingResearch"); hyp=mr.trading_hypothesis_create(research_id=research["id"],statement="test",direction="LONG")
    evidence=q.backtest_evidence_create(hyp["id"],dataset["id"],fs["id"],"EMA crossover","reference-v1",{}, {"trade_count":1,"net_return":0.01},{"fee_bps":10},{"fixed_bps":5})
    assert mem.get(hyp["id"])["metadata"]["status"]=="BACKTESTED" and mem.get(evidence["id"])
def test_mcp_quant_tools(tmp_path):
    app=create_server(MemoryService(Settings(tmp_path,tmp_path/".runtime/index/db.sqlite3")))
    result=asyncio.run(app.call_tool("market_dataset_validate",{"provider":"Fixture","market":"spot","symbol":"BTCUSDT","interval":"1h"}))
    assert result.is_error is False

def test_reference_runner_next_bar_deterministic():
    c=candles(80); r=BacktestRunner(); a={"initial_capital":1000,"fee_bps":10,"slippage_bps":5}
    one=r.run(c,"reference_ema_cross_v1",{"fast":2,"slow":3},a); two=r.run(c,"reference_ema_cross_v1",{"fast":2,"slow":3},a)
    assert one==two and one["execution_model"].endswith("open T+1")
    with pytest.raises(ValidationError): r.run(c,"nope",{},a)
