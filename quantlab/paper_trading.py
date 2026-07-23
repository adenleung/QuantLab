"""Phase 8 deterministic paper-trading simulation. SIMULATION ONLY.

This module has no network client and no executable-order transport.  Read-only
market-data adapters must materialize :class:`MarketEvent` objects before use.
"""
from __future__ import annotations

import csv,hashlib,json,math
try:
    import sqlite3
    SQLITE_BACKEND="stdlib-sqlite3"
except ImportError:  # Windows Application Control may block the bundled _sqlite3 DLL.
    import apsw
    class _ApswCompat:
        @staticmethod
        def connect(path:Path):return apsw.Connection(str(path))
    sqlite3=_ApswCompat()  # type: ignore[assignment]
    SQLITE_BACKEND="apsw"
from dataclasses import asdict,dataclass,field
from datetime import date,datetime,timedelta,timezone
from enum import Enum
from pathlib import Path
from typing import Any,Iterable,Mapping,Sequence

from .data import Bar,synthetic_bars

SIMULATION_ONLY=True


class DataMode(str,Enum):
    HISTORICAL="historical_replay";SYNTHETIC="deterministic_synthetic";DELAYED_READ_ONLY="delayed_live_read_only"
class ClockState(str,Enum):
    READY="ready";RUNNING="running";PAUSED="paused";STOPPED="stopped";COMPLETE="complete"
class OrderType(str,Enum):
    MARKET="market";LIMIT="limit"
class OrderSide(str,Enum):
    BUY="buy";SELL="sell"
class OrderStatus(str,Enum):
    CREATED="created";VALIDATED="validated";ACCEPTED="accepted";PARTIALLY_FILLED="partially_filled";FILLED="filled";CANCELLED="cancelled";REJECTED="rejected";EXPIRED="expired"


@dataclass(frozen=True,slots=True)
class SourceMetadata:
    source:str;retrieved_at:datetime;dataset_version:str;content_sha256:str;mode:DataMode=DataMode.HISTORICAL


@dataclass(frozen=True,slots=True)
class MarketEvent:
    event_id:str;symbol:str;event_time:datetime;available_time:datetime;bar:Bar;source:SourceMetadata
    split_ratio:float=1.;dividend_per_share:float=0.
    def __post_init__(self)->None:
        if not self.event_id or not self.symbol or self.available_time<self.event_time:raise ValueError("invalid event identity or availability")
        if self.bar.timestamp!=self.event_time or self.split_ratio<=0 or self.dividend_per_share<0:raise ValueError("invalid event payload")


@dataclass(frozen=True,slots=True)
class DataQualityEvent:
    event_id:str;symbol:str;event_time:datetime;kind:str;severity:str;message:str


@dataclass(frozen=True,slots=True)
class PaperConfig:
    initial_cash:float=100_000.;latency_seconds:int=0;spread_bps:float=4.;slippage_bps:float=2.;transaction_cost_bps:float=5.
    volume_participation:float=.1;maximum_position_fraction:float=.25;maximum_sector_fraction:float=.5;maximum_turnover:float=.5
    minimum_cash_reserve:float=.05;stale_after_seconds:int=86_400*3;daily_loss_pause:float=.05;drawdown_pause:float=.15;order_expiry_seconds:int=86_400*5
    session_weekdays:tuple[int,...]=(0,1,2,3,4);market_holidays:tuple[str,...]=()
    def __post_init__(self)->None:
        if self.initial_cash<=0 or min(self.latency_seconds,self.spread_bps,self.slippage_bps,self.transaction_cost_bps,self.stale_after_seconds,self.order_expiry_seconds)<0:raise ValueError("invalid paper configuration")
        for value in (self.volume_participation,self.maximum_position_fraction,self.maximum_sector_fraction,self.maximum_turnover,self.minimum_cash_reserve,self.daily_loss_pause,self.drawdown_pause):
            if not 0<=value<=1:raise ValueError("paper risk fractions must be in [0,1]")
        if not self.session_weekdays or any(day not in range(7) for day in self.session_weekdays):raise ValueError("invalid market session weekdays")


@dataclass(slots=True)
class SimulatedOrder:
    order_id:str;client_order_id:str;intent_id:str;symbol:str;side:OrderSide;quantity:int;order_type:OrderType;created_at:datetime
    eligible_at:datetime;expires_at:datetime;limit_price:float|None=None;status:OrderStatus=OrderStatus.CREATED;filled_quantity:int=0;reason:str=""
    @property
    def remaining(self)->int:return self.quantity-self.filled_quantity


@dataclass(frozen=True,slots=True)
class SimulatedFill:
    fill_id:str;order_id:str;event_id:str;symbol:str;side:OrderSide;quantity:int;price:float;cost:float;timestamp:datetime


@dataclass(slots=True)
class Position:
    symbol:str;quantity:int=0;average_cost:float=0.;realized_pnl:float=0.


def _canonical(value:Any)->str:
    return json.dumps(value,sort_keys=True,separators=(",",":"),default=lambda item:item.isoformat() if isinstance(item,(datetime,date)) else (item.value if isinstance(item,Enum) else str(item)))
def _digest(value:Any)->str:return hashlib.sha256(_canonical(value).encode()).hexdigest().upper()


def events_from_bars(symbol:str,bars:Sequence[Bar],*,mode:DataMode=DataMode.HISTORICAL,delay:timedelta=timedelta(0),source:str="local",dataset_version:str="v1",retrieved_at:datetime|None=None)->list[MarketEvent]:
    retrieved=retrieved_at or datetime(2020,1,1,tzinfo=timezone.utc);content_hash=_digest([bar.to_row() for bar in bars]);meta=SourceMetadata(source,retrieved,dataset_version,content_hash,mode)
    return [MarketEvent(_digest((symbol,bar.timestamp.isoformat(),dataset_version))[:24],symbol,bar.timestamp,bar.timestamp+delay,bar,meta) for bar in bars]


def deterministic_synthetic_events(symbols:Sequence[str],days:int=120,seed:int=7)->list[MarketEvent]:
    events=[]
    for index,symbol in enumerate(symbols):events.extend(events_from_bars(symbol,synthetic_bars(days,seed+index),mode=DataMode.SYNTHETIC,source="quantlab_synthetic",dataset_version=f"seed-{seed+index}"))
    return sorted(events,key=lambda event:(event.available_time,event.event_time,event.symbol,event.event_id))


def validate_market_events(events:Sequence[MarketEvent],*,stale_after:timedelta=timedelta(days=3),session_weekdays:set[int]|None=None,holidays:set[date]|None=None)->list[DataQualityEvent]:
    weekdays=session_weekdays or {0,1,2,3,4};holidays=holidays or set();issues=[];seen=set();last={}
    for event in sorted(events,key=lambda item:(item.available_time,item.event_time,item.symbol)):
        key=(event.symbol,event.event_time)
        if key in seen:issues.append(DataQualityEvent(event.event_id,event.symbol,event.event_time,"duplicate_bar","error","duplicate symbol/event-time bar"))
        seen.add(key)
        if event.event_time.weekday() not in weekdays:issues.append(DataQualityEvent(event.event_id,event.symbol,event.event_time,"non_session_bar","warning","bar falls outside configured weekday session"))
        if event.event_time.date() in holidays:issues.append(DataQualityEvent(event.event_id,event.symbol,event.event_time,"holiday_bar","warning","bar falls on configured market holiday"))
        if event.symbol in last:
            delta=event.event_time-last[event.symbol]
            if delta>stale_after:issues.append(DataQualityEvent(event.event_id,event.symbol,event.event_time,"missing_or_stale_gap","warning",f"gap of {delta.total_seconds():.0f} seconds"))
            if delta.total_seconds()<0:issues.append(DataQualityEvent(event.event_id,event.symbol,event.event_time,"out_of_order","error","event time moved backwards"))
        last[event.symbol]=max(last.get(event.symbol,event.event_time),event.event_time)
        if event.available_time>event.event_time:issues.append(DataQualityEvent(event.event_id,event.symbol,event.event_time,"delayed_data","info",f"available at {event.available_time.isoformat()}"))
    return issues


def write_immutable_snapshot(path:str|Path,events:Sequence[MarketEvent])->str:
    payload=[{"event_id":event.event_id,"symbol":event.symbol,"event_time":event.event_time.isoformat(),"available_time":event.available_time.isoformat(),"bar":event.bar.to_row(),"source":asdict(event.source),"split_ratio":event.split_ratio,"dividend_per_share":event.dividend_per_share} for event in events]
    text=_canonical(payload);digest=hashlib.sha256(text.encode()).hexdigest().upper();output=Path(path)
    if output.exists() and output.read_text(encoding="utf-8")!=text:raise FileExistsError("immutable snapshot already exists with different content")
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(text,encoding="utf-8");return digest


class SimulationClock:
    def __init__(self,events:Sequence[MarketEvent],start:datetime|None=None)->None:
        self.events=sorted(events,key=lambda event:(event.available_time,event.event_time,event.symbol,event.event_id));self.index=0;self.now=start or (self.events[0].available_time if self.events else datetime(1970,1,1,tzinfo=timezone.utc));self.state=ClockState.READY
    def start(self)->None:
        if self.state in {ClockState.STOPPED,ClockState.COMPLETE}:raise RuntimeError("clock cannot restart after stop/completion")
        self.state=ClockState.RUNNING
    def pause(self)->None:
        if self.state is ClockState.RUNNING:self.state=ClockState.PAUSED
    def resume(self)->None:
        if self.state is not ClockState.PAUSED:raise RuntimeError("only a paused clock can resume")
        self.state=ClockState.RUNNING
    def stop(self)->None:self.state=ClockState.STOPPED
    def step(self)->MarketEvent|None:
        if self.state not in {ClockState.RUNNING,ClockState.PAUSED}:raise RuntimeError("clock is not active")
        if self.index>=len(self.events):self.state=ClockState.COMPLETE;return None
        event=self.events[self.index];self.index+=1;self.now=max(self.now,event.available_time)
        if self.index>=len(self.events):self.state=ClockState.COMPLETE
        return event
    def checkpoint(self)->dict[str,Any]:return {"index":self.index,"now":self.now.isoformat(),"state":self.state.value}
    def restore(self,state:Mapping[str,Any])->None:
        self.index=int(state["index"]);self.now=datetime.fromisoformat(str(state["now"]));self.state=ClockState(str(state["state"]))


class PaperStore:
    """Transactional append log and atomic checkpoint store."""
    CATEGORIES=("portfolio_snapshots","positions","strategy_intents","risk_approved_targets","simulated_orders","simulated_fills","performance","risk_limit_usage","data_quality_events","alerts","audit_events")
    def __init__(self,path:str|Path)->None:
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True);self.connection=sqlite3.connect(self.path);self.connection.execute("PRAGMA foreign_keys=ON");self.migrate()
    def migrate(self)->None:
        with self.connection:
            self.connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS records(sequence INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL, record_id TEXT NOT NULL, event_time TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(category,record_id))")
            self.connection.execute("CREATE INDEX IF NOT EXISTS idx_records_category_sequence ON records(category,sequence)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS processed_events(event_id TEXT PRIMARY KEY, processed_at TEXT NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS client_commands(command_id TEXT PRIMARY KEY, result TEXT NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS checkpoints(checkpoint_id INTEGER PRIMARY KEY CHECK(checkpoint_id=1), payload TEXT NOT NULL, updated_at TEXT NOT NULL)")
            self.connection.execute("INSERT OR IGNORE INTO schema_migrations VALUES(1,?)",(datetime.now(timezone.utc).isoformat(),))
    def append(self,category:str,record_id:str,event_time:datetime,payload:Mapping[str,Any])->bool:
        if category not in self.CATEGORIES:raise ValueError("unknown record category")
        counter=getattr(self.connection,"total_changes",None)
        if counter is None:counter=getattr(self.connection,"totalchanges")
        before=counter() if callable(counter) else counter
        with self.connection:
            self.connection.execute("INSERT OR IGNORE INTO records(category,record_id,event_time,payload) VALUES(?,?,?,?)",(category,record_id,event_time.isoformat(),_canonical(payload)))
        counter=getattr(self.connection,"total_changes",None)
        if counter is None:counter=getattr(self.connection,"totalchanges")
        after=counter() if callable(counter) else counter;return after>before
    def processed(self,event_id:str)->bool:return self.connection.execute("SELECT 1 FROM processed_events WHERE event_id=?",(event_id,)).fetchone() is not None
    def mark_processed(self,event_id:str,when:datetime)->None:
        with self.connection:self.connection.execute("INSERT OR IGNORE INTO processed_events VALUES(?,?)",(event_id,when.isoformat()))
    def save_checkpoint(self,payload:Mapping[str,Any],when:datetime)->None:
        with self.connection:self.connection.execute("INSERT INTO checkpoints VALUES(1,?,?) ON CONFLICT(checkpoint_id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at",(_canonical(payload),when.isoformat()))
    def load_checkpoint(self)->dict[str,Any]|None:
        row=self.connection.execute("SELECT payload FROM checkpoints WHERE checkpoint_id=1").fetchone();return json.loads(row[0]) if row else None
    def rows(self,category:str,offset:int=0,limit:int=10_000)->list[dict[str,Any]]:
        if limit<=0 or limit>100_000:raise ValueError("invalid bounded query limit")
        return [json.loads(row[0]) for row in self.connection.execute("SELECT payload FROM records WHERE category=? ORDER BY sequence LIMIT ? OFFSET ?",(category,limit,offset))]
    def close(self)->None:self.connection.close()


class PaperTradingEngine:
    def __init__(self,clock:SimulationClock,store:PaperStore,config:PaperConfig=PaperConfig(),*,sectors:Mapping[str,str]|None=None,benchmark_symbol:str|None=None,run_id:str="phase8") -> None:
        self.clock=clock;self.store=store;self.config=config;self.sectors=dict(sectors or {});self.benchmark_symbol=benchmark_symbol;self.run_id=run_id
        self.cash=config.initial_cash;self.positions:dict[str,Position]={};self.orders:dict[str,SimulatedOrder]={};self.fills:dict[str,SimulatedFill]={};self.last_events:dict[str,MarketEvent]={}
        self.audit=[];self.alerts=[];self.turnover=0.;self.costs=0.;self.peak_nav=config.initial_cash;self.day_start_nav=config.initial_cash;self.current_day:date|None=None;self.simulation_paused=False;self.benchmark_initial_price:float|None=None
        for issue in validate_market_events(clock.events,stale_after=timedelta(seconds=config.stale_after_seconds),session_weekdays=set(config.session_weekdays),holidays={date.fromisoformat(value) for value in config.market_holidays}):
            self._record("data_quality_events",_digest(asdict(issue))[:24],issue.event_time,asdict(issue))
    def _record(self,category:str,record_id:str,when:datetime,payload:Mapping[str,Any])->None:self.store.append(category,record_id,when,{"simulation_only":True,"run_id":self.run_id,**payload})
    def _transition(self,order:SimulatedOrder,status:OrderStatus,reason:str,when:datetime)->None:
        order.status=status;order.reason=reason;entry={"order_id":order.order_id,"status":status.value,"reason":reason,"timestamp":when.isoformat()};self.audit.append(entry);transition_id=_digest(entry)[:24];self._record("audit_events",transition_id,when,entry)
        self._record("simulated_orders",transition_id,when,{"order_id":order.order_id,"client_order_id":order.client_order_id,"intent_id":order.intent_id,"symbol":order.symbol,"side":order.side.value,"quantity":order.quantity,"filled_quantity":order.filled_quantity,"remaining_quantity":order.remaining,"order_type":order.order_type.value,"limit_price":order.limit_price,"status":status.value,"reason":reason,"created_at":order.created_at.isoformat(),"eligible_at":order.eligible_at.isoformat(),"expires_at":order.expires_at.isoformat()})
    def nav(self)->float:return self.cash+sum(position.quantity*self.last_events[symbol].bar.close for symbol,position in self.positions.items() if symbol in self.last_events)
    def unrealized_pnl(self)->float:return sum((self.last_events[symbol].bar.close-position.average_cost)*position.quantity for symbol,position in self.positions.items() if symbol in self.last_events)
    def reconcile(self)->dict[str,float]:
        position_value=sum(position.quantity*self.last_events[symbol].bar.close for symbol,position in self.positions.items() if symbol in self.last_events);nav=self.cash+position_value
        if abs(nav-self.nav())>1e-8 or self.cash< -1e-8 or any(position.quantity<0 for position in self.positions.values()):raise RuntimeError("portfolio reconciliation failed")
        return {"cash":self.cash,"position_value":position_value,"nav":nav,"realized_pnl":sum(position.realized_pnl for position in self.positions.values()),"unrealized_pnl":self.unrealized_pnl(),"costs":self.costs}
    def submit_intent(self,command_id:str,symbol:str,side:OrderSide,quantity:int,order_type:OrderType,created_at:datetime,limit_price:float|None=None)->SimulatedOrder:
        if command_id in self.orders:return self.orders[command_id]
        if quantity<=0 or (order_type is OrderType.LIMIT and (limit_price is None or limit_price<=0)):raise ValueError("invalid simulated order intent")
        intent_id=_digest((command_id,symbol,side.value,quantity,created_at.isoformat()))[:24];self._record("strategy_intents",intent_id,created_at,{"intent_id":intent_id,"symbol":symbol,"side":side.value,"quantity":quantity,"order_type":order_type.value})
        order=SimulatedOrder(command_id,command_id,intent_id,symbol,side,quantity,order_type,created_at,created_at+timedelta(seconds=self.config.latency_seconds),created_at+timedelta(seconds=self.config.order_expiry_seconds),limit_price)
        self.orders[command_id]=order;self._transition(order,OrderStatus.CREATED,"strategy intent received",created_at);self._validate_order(order,created_at);self.save_checkpoint();return order
    def _validate_order(self,order:SimulatedOrder,when:datetime)->None:
        event=self.last_events.get(order.symbol)
        if self.simulation_paused:self._transition(order,OrderStatus.REJECTED,"simulation risk pause active",when);return
        if event is None:self._transition(order,OrderStatus.REJECTED,"market data unavailable",when);return
        if when-event.available_time>timedelta(seconds=self.config.stale_after_seconds):self._transition(order,OrderStatus.REJECTED,"stale market data",when);return
        if order.side is OrderSide.SELL and order.quantity>self.positions.get(order.symbol,Position(order.symbol)).quantity:self._transition(order,OrderStatus.REJECTED,"short selling disabled",when);return
        price=order.limit_price or event.bar.close;nav=max(self.nav(),1e-12);projected=self.positions.get(order.symbol,Position(order.symbol)).quantity+(order.quantity if order.side is OrderSide.BUY else -order.quantity)
        if projected*price>nav*self.config.maximum_position_fraction+1e-9:self._transition(order,OrderStatus.REJECTED,"maximum position limit",when);return
        sector=self.sectors.get(order.symbol,"unknown");sector_value=sum(position.quantity*self.last_events[symbol].bar.close for symbol,position in self.positions.items() if self.sectors.get(symbol,"unknown")==sector and symbol in self.last_events)+((order.quantity*price) if order.side is OrderSide.BUY else -(order.quantity*price))
        if sector_value>nav*self.config.maximum_sector_fraction+1e-9:self._transition(order,OrderStatus.REJECTED,"maximum sector limit",when);return
        notional=order.quantity*price
        if order.side is OrderSide.BUY and self.cash-notional<self.config.initial_cash*self.config.minimum_cash_reserve:self._transition(order,OrderStatus.REJECTED,"cash reserve or insufficient cash",when);return
        if notional/nav>self.config.maximum_turnover+1e-9:self._transition(order,OrderStatus.REJECTED,"turnover limit",when);return
        approved_id=f"approved-{order.order_id}";self._record("risk_approved_targets",approved_id,when,{"approved_target_id":approved_id,"intent_id":order.intent_id,"order_id":order.order_id,"symbol":order.symbol,"approved_quantity":order.quantity,"side":order.side.value,"reference_price":price,"reason":"all pre-trade risk checks passed"})
        self._transition(order,OrderStatus.VALIDATED,"pre-trade checks passed",when);self._transition(order,OrderStatus.ACCEPTED,"simulated order accepted",when)
    def cancel(self,order_id:str,when:datetime,reason:str="client cancellation")->None:
        order=self.orders[order_id]
        if order.status in {OrderStatus.ACCEPTED,OrderStatus.PARTIALLY_FILLED}:self._transition(order,OrderStatus.CANCELLED,reason,when);self.save_checkpoint()
    def process_next(self)->MarketEvent|None:
        event=self.clock.step()
        if event is None:return None
        if self.store.processed(event.event_id):return event
        if event.available_time>self.clock.now:raise RuntimeError("future market data reached engine")
        if event.event_time.weekday() not in self.config.session_weekdays or event.event_time.date().isoformat() in self.config.market_holidays:
            self._record("audit_events",f"session-skip-{event.event_id}",event.available_time,{"kind":"non_session_skip","event_id":event.event_id,"symbol":event.symbol,"reason":"configured weekend or holiday"});self.store.mark_processed(event.event_id,event.available_time);self.save_checkpoint();return event
        prior=self.last_events.get(event.symbol)
        if prior and event.event_time<=prior.event_time:
            issue={"event_id":event.event_id,"symbol":event.symbol,"kind":"duplicate_or_out_of_order","message":"event not applied"};self._record("data_quality_events",event.event_id,event.available_time,issue);self.store.mark_processed(event.event_id,event.available_time);return event
        self.last_events[event.symbol]=event;self._apply_corporate_actions(event);self._process_orders(event);self._mark(event);self.store.mark_processed(event.event_id,event.available_time);self.save_checkpoint();return event
    def _apply_corporate_actions(self,event:MarketEvent)->None:
        position=self.positions.get(event.symbol)
        if position and event.split_ratio!=1:
            position.quantity=int(round(position.quantity*event.split_ratio));position.average_cost/=event.split_ratio;self._record("audit_events",f"split-{event.event_id}",event.available_time,{"kind":"split","symbol":event.symbol,"ratio":event.split_ratio})
        if position and event.dividend_per_share:
            amount=position.quantity*event.dividend_per_share;self.cash+=amount;self._record("audit_events",f"dividend-{event.event_id}",event.available_time,{"kind":"dividend","symbol":event.symbol,"amount":amount})
    def _process_orders(self,event:MarketEvent)->None:
        for order in sorted(self.orders.values(),key=lambda item:(item.created_at,item.order_id)):
            if order.symbol!=event.symbol or order.status not in {OrderStatus.ACCEPTED,OrderStatus.PARTIALLY_FILLED}:continue
            if event.available_time<order.eligible_at:continue
            if event.available_time>order.expires_at:self._transition(order,OrderStatus.EXPIRED,"unfilled order expired",event.available_time);continue
            if order.order_type is OrderType.LIMIT:
                executable=(order.side is OrderSide.BUY and event.bar.low<=float(order.limit_price)) or (order.side is OrderSide.SELL and event.bar.high>=float(order.limit_price))
                if not executable:continue
                reference=min(event.bar.open,float(order.limit_price)) if order.side is OrderSide.BUY else max(event.bar.open,float(order.limit_price))
            else:reference=event.bar.open
            capacity=max(0,int(math.floor(event.bar.volume*self.config.volume_participation)));quantity=min(order.remaining,capacity)
            if quantity<=0:continue
            direction=1 if order.side is OrderSide.BUY else -1;price=reference*(1+direction*(self.config.spread_bps/2+self.config.slippage_bps)/10_000);notional=quantity*price;cost=notional*self.config.transaction_cost_bps/10_000
            if order.side is OrderSide.BUY and notional+cost>self.cash-self.config.initial_cash*self.config.minimum_cash_reserve:
                self._transition(order,OrderStatus.REJECTED,"insufficient cash at fill",event.available_time);continue
            fill_id=_digest((order.order_id,event.event_id,order.filled_quantity,quantity))[:24]
            if fill_id in self.fills:continue
            fill=SimulatedFill(fill_id,order.order_id,event.event_id,event.symbol,order.side,quantity,price,cost,event.available_time);self.fills[fill_id]=fill;self._apply_fill(fill);order.filled_quantity+=quantity
            self._record("simulated_fills",fill_id,event.available_time,{**asdict(fill),"side":fill.side.value})
            self._transition(order,OrderStatus.FILLED if order.remaining==0 else OrderStatus.PARTIALLY_FILLED,"simulated fill applied",event.available_time)
    def _apply_fill(self,fill:SimulatedFill)->None:
        position=self.positions.setdefault(fill.symbol,Position(fill.symbol));notional=fill.quantity*fill.price
        if fill.side is OrderSide.BUY:
            total=position.average_cost*position.quantity+notional+fill.cost;position.quantity+=fill.quantity;position.average_cost=total/position.quantity;self.cash-=notional+fill.cost
        else:
            position.realized_pnl+=(fill.price-position.average_cost)*fill.quantity-fill.cost;position.quantity-=fill.quantity;self.cash+=notional-fill.cost
            if position.quantity==0:position.average_cost=0.
        self.turnover+=notional;self.costs+=fill.cost;self.reconcile()
    def _mark(self,event:MarketEvent)->None:
        nav=self.nav();day=event.event_time.date()
        if event.symbol==self.benchmark_symbol and self.benchmark_initial_price is None:self.benchmark_initial_price=event.bar.close
        if self.current_day!=day:self.current_day=day;self.day_start_nav=nav
        self.peak_nav=max(self.peak_nav,nav);daily_loss=nav/self.day_start_nav-1 if self.day_start_nav else 0.;drawdown=nav/self.peak_nav-1 if self.peak_nav else 0.
        if daily_loss<=-self.config.daily_loss_pause or drawdown<=-self.config.drawdown_pause:
            self.simulation_paused=True;alert={"kind":"risk_pause","daily_loss":daily_loss,"drawdown":drawdown,"timestamp":event.available_time.isoformat()};self.alerts.append(alert);self._record("alerts",_digest(alert)[:24],event.available_time,alert)
        benchmark_price=self.last_events[self.benchmark_symbol].bar.close if self.benchmark_symbol in self.last_events else None;benchmark_return=benchmark_price/self.benchmark_initial_price-1 if benchmark_price is not None and self.benchmark_initial_price else None
        rec=self.reconcile();snapshot={**rec,"timestamp":event.available_time.isoformat(),"benchmark_symbol":self.benchmark_symbol,"benchmark_price":benchmark_price,"benchmark_return":benchmark_return}
        self._record("portfolio_snapshots",event.event_id,event.available_time,snapshot);self._record("performance",event.event_id,event.available_time,{"nav":nav,"daily_return":daily_loss,"drawdown":drawdown,"turnover_notional":self.turnover,"benchmark_return":benchmark_return})
        self._record("risk_limit_usage",event.event_id,event.available_time,{"daily_loss":daily_loss,"drawdown":drawdown,"paused":self.simulation_paused})
        for symbol,position in sorted(self.positions.items()):self._record("positions",f"{event.event_id}-{symbol}",event.available_time,{"symbol":symbol,**asdict(position),"market_price":self.last_events[symbol].bar.close if symbol in self.last_events else None})
    def run(self)->None:
        if self.clock.state is ClockState.READY:self.clock.start()
        while self.clock.state is ClockState.RUNNING:self.process_next()
    def state(self)->dict[str,Any]:
        return {"simulation_only":True,"run_id":self.run_id,"clock":self.clock.checkpoint(),"cash":self.cash,"positions":{key:asdict(value) for key,value in self.positions.items()},"orders":{key:{**asdict(value),"side":value.side.value,"order_type":value.order_type.value,"status":value.status.value} for key,value in self.orders.items()},"fills":{key:{**asdict(value),"side":value.side.value} for key,value in self.fills.items()},
            "last_events":{key:{"event_id":value.event_id,"symbol":value.symbol,"event_time":value.event_time.isoformat(),"available_time":value.available_time.isoformat(),"bar":value.bar.to_row(),"source":{"source":value.source.source,"retrieved_at":value.source.retrieved_at.isoformat(),"dataset_version":value.source.dataset_version,"content_sha256":value.source.content_sha256,"mode":value.source.mode.value},"split_ratio":value.split_ratio,"dividend_per_share":value.dividend_per_share} for key,value in self.last_events.items()},
            "turnover":self.turnover,"costs":self.costs,"peak_nav":self.peak_nav,"day_start_nav":self.day_start_nav,"current_day":self.current_day.isoformat() if self.current_day else None,"simulation_paused":self.simulation_paused,"benchmark_initial_price":self.benchmark_initial_price}
    def save_checkpoint(self)->None:self.store.save_checkpoint(self.state(),self.clock.now)
    def restore(self)->None:
        state=self.store.load_checkpoint()
        if not state:return
        self.clock.restore(state["clock"]);self.cash=float(state["cash"]);self.positions={key:Position(**value) for key,value in state["positions"].items()}
        self.orders={key:SimulatedOrder(**{**value,"side":OrderSide(value["side"]),"order_type":OrderType(value["order_type"]),"status":OrderStatus(value["status"]),"created_at":datetime.fromisoformat(value["created_at"]),"eligible_at":datetime.fromisoformat(value["eligible_at"]),"expires_at":datetime.fromisoformat(value["expires_at"])}) for key,value in state["orders"].items()}
        self.fills={key:SimulatedFill(**{**value,"side":OrderSide(value["side"]),"timestamp":datetime.fromisoformat(value["timestamp"])}) for key,value in state["fills"].items()}
        self.last_events={key:MarketEvent(value["event_id"],value["symbol"],datetime.fromisoformat(value["event_time"]),datetime.fromisoformat(value["available_time"]),Bar.from_row(value["bar"]),SourceMetadata(value["source"]["source"],datetime.fromisoformat(value["source"]["retrieved_at"]),value["source"]["dataset_version"],value["source"]["content_sha256"],DataMode(value["source"].get("mode",DataMode.HISTORICAL.value))),float(value["split_ratio"]),float(value["dividend_per_share"])) for key,value in state.get("last_events",{}).items()}
        self.turnover=float(state["turnover"]);self.costs=float(state["costs"]);self.peak_nav=float(state["peak_nav"]);self.day_start_nav=float(state["day_start_nav"]);self.current_day=date.fromisoformat(state["current_day"]) if state["current_day"] else None;self.simulation_paused=bool(state["simulation_paused"]);self.benchmark_initial_price=state.get("benchmark_initial_price")


def export_paper_run(engine:PaperTradingEngine,output_dir:str|Path)->dict[str,Path]:
    output=Path(output_dir);output.mkdir(parents=True,exist_ok=True);paths={}
    for category in PaperStore.CATEGORIES:
        rows=engine.store.rows(category);path=output/f"{category}.csv";paths[category]=path
        fields=sorted({key for row in rows for key in row}) if rows else ["simulation_only","run_id"]
        with path.open("w",newline="",encoding="utf-8") as handle:
            writer=csv.DictWriter(handle,fieldnames=fields,extrasaction="ignore");writer.writeheader()
            for row in rows:writer.writerow({key:_canonical(value) if isinstance(value,(dict,list)) else value for key,value in row.items()})
    zero_cost=engine.config.spread_bps==engine.config.slippage_bps==engine.config.transaction_cost_bps==0
    manifest={"phase":"8","simulation_only":True,"run_id":engine.run_id,"schema_version":1,"sqlite_backend":SQLITE_BACKEND,"run_classification":"UNREALISTIC NO-COST DIAGNOSTIC" if zero_cost else "PRIMARY COST-INCLUSIVE SIMULATION","configuration":asdict(engine.config),"clock":engine.clock.checkpoint(),"reconciliation":engine.reconcile(),"interface_states":["loading","ready","running","paused","complete","unavailable_data","degraded_data_quality","risk_paused","stopped"],"exports":{name:path.name for name,path in paths.items()},"export_sha256":{name:hashlib.sha256(path.read_bytes()).hexdigest().upper() for name,path in paths.items()},"limitations":["simulation only","no executable-order transport","no leverage, margin, shorts, derivatives, or real money"]}
    manifest_path=output/"run_manifest.json";manifest_path.write_text(json.dumps(manifest,indent=2,sort_keys=True,default=str),encoding="utf-8");paths["run_manifest"]=manifest_path;return paths
