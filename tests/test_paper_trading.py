from __future__ import annotations

import csv,json,tempfile,unittest
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from pathlib import Path

from quantlab.data import Bar
from quantlab.paper_trading import (ClockState,DataMode,MarketEvent,OrderSide,OrderStatus,OrderType,PaperConfig,PaperStore,
    PaperTradingEngine,SimulationClock,SourceMetadata,deterministic_synthetic_events,events_from_bars,export_paper_run,
    validate_market_events,write_immutable_snapshot)


def bars(prices=(100,101,102,103),volumes=None):
    start=datetime(2024,1,2,tzinfo=timezone.utc);volumes=volumes or [1000]*len(prices)
    return [Bar(start+timedelta(days=i),price,price+1,price-1,price,volumes[i]) for i,price in enumerate(prices)]


def engine_for(directory,prices=(100,101,102,103),volumes=None,config=None,events=None,sectors=None):
    events=events or events_from_bars("AAA",bars(prices,volumes),retrieved_at=datetime(2024,1,1,tzinfo=timezone.utc))
    config=replace(config or PaperConfig(maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=0),session_weekdays=tuple(range(7)))
    clock=SimulationClock(events);store=PaperStore(Path(directory)/"paper.sqlite");engine=PaperTradingEngine(clock,store,config,sectors=sectors or {"AAA":"tech"})
    return engine,store


class PaperDataClockTests(unittest.TestCase):
    def test_synthetic_events_and_availability_are_deterministic(self):
        first=deterministic_synthetic_events(("A","B"),10,3);second=deterministic_synthetic_events(("A","B"),10,3)
        self.assertEqual(first,second);self.assertTrue(all(event.available_time>=event.event_time for event in first))

    def test_quality_detects_duplicate_delayed_and_stale(self):
        sample=events_from_bars("AAA",bars((100,101)),delay=timedelta(hours=1));duplicate=[sample[0],sample[0],replace(sample[1],event_time=sample[1].event_time+timedelta(days=5),available_time=sample[1].available_time+timedelta(days=5),bar=replace(sample[1].bar,timestamp=sample[1].event_time+timedelta(days=5)))]
        kinds={item.kind for item in validate_market_events(duplicate,stale_after=timedelta(days=2),holidays={sample[0].event_time.date()})};self.assertTrue({"duplicate_bar","delayed_data","missing_or_stale_gap","holiday_bar"}.issubset(kinds))

    def test_immutable_snapshot_hash_and_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            events=events_from_bars("AAA",bars());path=Path(directory)/"snapshot.json";first=write_immutable_snapshot(path,events)
            self.assertEqual(first,write_immutable_snapshot(path,events))
            with self.assertRaises(FileExistsError):write_immutable_snapshot(path,events[:-1])

    def test_clock_pause_resume_step_stop_and_restore(self):
        events=events_from_bars("AAA",bars());clock=SimulationClock(events);clock.start();clock.pause();event=clock.step();state=clock.checkpoint()
        other=SimulationClock(events);other.restore(state);self.assertEqual(other.index,1);self.assertEqual(event.event_id,events[0].event_id);other.resume();other.stop();self.assertEqual(other.state,ClockState.STOPPED)


class PaperOrderAccountingTests(unittest.TestCase):
    def test_market_order_partial_fill_and_accounting_conservation(self):
        with tempfile.TemporaryDirectory() as directory:
            config=PaperConfig(volume_participation=.1,maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=0,spread_bps=0,slippage_bps=0,transaction_cost_bps=0)
            engine,store=engine_for(directory,volumes=[20,20,20,20],config=config);engine.clock.start();engine.process_next();order=engine.submit_intent("o1","AAA",OrderSide.BUY,5,OrderType.MARKET,engine.clock.now)
            engine.process_next();self.assertEqual(order.status,OrderStatus.PARTIALLY_FILLED);self.assertEqual(order.filled_quantity,2);engine.process_next();engine.process_next();self.assertEqual(order.status,OrderStatus.FILLED);self.assertEqual(order.filled_quantity,5)
            rec=engine.reconcile();self.assertAlmostEqual(rec["nav"],rec["cash"]+rec["position_value"]);store.close()

    def test_limit_latency_cancellation_and_expiry(self):
        with tempfile.TemporaryDirectory() as directory:
            config=PaperConfig(latency_seconds=86_400*2,order_expiry_seconds=86_400,maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=0)
            engine,store=engine_for(directory,config=config);engine.clock.start();engine.process_next();order=engine.submit_intent("limit","AAA",OrderSide.BUY,1,OrderType.LIMIT,engine.clock.now,99)
            engine.process_next();self.assertEqual(order.filled_quantity,0);engine.cancel(order.order_id,engine.clock.now);self.assertEqual(order.status,OrderStatus.CANCELLED)
            expiring=engine.submit_intent("expire","AAA",OrderSide.BUY,1,OrderType.LIMIT,engine.clock.now,1);engine.process_next();engine.process_next();self.assertEqual(expiring.status,OrderStatus.EXPIRED);store.close()

    def test_rejections_for_cash_position_sector_stale_and_short(self):
        with tempfile.TemporaryDirectory() as directory:
            config=PaperConfig(initial_cash=1000,maximum_position_fraction=.2,maximum_sector_fraction=.2,maximum_turnover=1,minimum_cash_reserve=.1,stale_after_seconds=0)
            engine,store=engine_for(directory,config=config);engine.clock.start();engine.process_next()
            too_large=engine.submit_intent("large","AAA",OrderSide.BUY,10,OrderType.MARKET,engine.clock.now);self.assertEqual(too_large.status,OrderStatus.REJECTED)
            short=engine.submit_intent("short","AAA",OrderSide.SELL,1,OrderType.MARKET,engine.clock.now);self.assertEqual(short.status,OrderStatus.REJECTED);store.close()

    def test_sector_cash_reserve_and_turnover_reasons(self):
        cases=((PaperConfig(initial_cash=1000,maximum_position_fraction=1,maximum_sector_fraction=.2,maximum_turnover=1,minimum_cash_reserve=0),3,"maximum sector limit"),
               (PaperConfig(initial_cash=1000,maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=.9),2,"cash reserve or insufficient cash"),
               (PaperConfig(initial_cash=1000,maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=.1,minimum_cash_reserve=0),2,"turnover limit"))
        for config,quantity,reason in cases:
            with self.subTest(reason=reason),tempfile.TemporaryDirectory() as directory:
                engine,store=engine_for(directory,config=config);engine.clock.start();engine.process_next();order=engine.submit_intent(reason,"AAA",OrderSide.BUY,quantity,OrderType.MARKET,engine.clock.now);self.assertEqual(order.reason,reason);store.close()

    def test_split_and_dividend_accounting(self):
        with tempfile.TemporaryDirectory() as directory:
            events=events_from_bars("AAA",bars((100,100,50)));events[2]=replace(events[2],split_ratio=2.,dividend_per_share=1.)
            config=PaperConfig(maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=0,spread_bps=0,slippage_bps=0,transaction_cost_bps=0)
            engine,store=engine_for(directory,events=events,config=config);engine.clock.start();engine.process_next();engine.submit_intent("buy","AAA",OrderSide.BUY,10,OrderType.MARKET,engine.clock.now);engine.process_next();cash=engine.cash;engine.process_next()
            self.assertEqual(engine.positions["AAA"].quantity,20);self.assertEqual(engine.positions["AAA"].average_cost,50);self.assertEqual(engine.cash,cash+20);engine.reconcile();store.close()

    def test_daily_drawdown_pause_blocks_new_intent(self):
        with tempfile.TemporaryDirectory() as directory:
            config=PaperConfig(maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=0,daily_loss_pause=.01,drawdown_pause=.01,spread_bps=0,slippage_bps=0,transaction_cost_bps=0)
            engine,store=engine_for(directory,prices=(100,100,50),config=config);engine.clock.start();engine.process_next();engine.submit_intent("buy","AAA",OrderSide.BUY,500,OrderType.MARKET,engine.clock.now);engine.process_next();engine.process_next();self.assertTrue(engine.simulation_paused)
            blocked=engine.submit_intent("blocked","AAA",OrderSide.BUY,1,OrderType.MARKET,engine.clock.now);self.assertEqual(blocked.status,OrderStatus.REJECTED);store.close()

    def test_idempotent_commands_and_repeated_events(self):
        with tempfile.TemporaryDirectory() as directory:
            original=events_from_bars("AAA",bars((100,101,102)));events=[original[0],original[1],original[1],original[2]]
            engine,store=engine_for(directory,events=events);engine.clock.start();engine.process_next();first=engine.submit_intent("same","AAA",OrderSide.BUY,1,OrderType.MARKET,engine.clock.now);second=engine.submit_intent("same","AAA",OrderSide.BUY,1,OrderType.MARKET,engine.clock.now);self.assertIs(first,second)
            while engine.clock.state is ClockState.RUNNING:engine.process_next()
            self.assertEqual(len(engine.fills),1);store.close()


class PaperRecoveryExportTests(unittest.TestCase):
    def test_checkpoint_round_trip_at_every_order_state(self):
        for status in OrderStatus:
            with self.subTest(status=status.value),tempfile.TemporaryDirectory() as directory:
                config=PaperConfig(latency_seconds=86_400,maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=0)
                engine,store=engine_for(directory,config=config);engine.clock.start();engine.process_next();order=engine.submit_intent("state","AAA",OrderSide.BUY,2,OrderType.MARKET,engine.clock.now);order.status=status;order.filled_quantity=1 if status is OrderStatus.PARTIALLY_FILLED else (2 if status is OrderStatus.FILLED else 0);engine.save_checkpoint();store.close()
                restored_store=PaperStore(Path(directory)/"paper.sqlite");restored=PaperTradingEngine(SimulationClock(events_from_bars("AAA",bars())),restored_store,config,sectors={"AAA":"tech"});restored.restore();self.assertEqual(restored.orders["state"].status,status);self.assertEqual(restored.orders["state"].filled_quantity,order.filled_quantity);restored_store.close()

    def test_checkpoint_recovery_from_accepted_state(self):
        with tempfile.TemporaryDirectory() as directory:
            config=PaperConfig(latency_seconds=86_400*2,maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=0)
            engine,store=engine_for(directory,config=config);engine.clock.start();engine.process_next();engine.submit_intent("accepted","AAA",OrderSide.BUY,1,OrderType.MARKET,engine.clock.now);self.assertEqual(engine.orders["accepted"].status,OrderStatus.ACCEPTED);store.close()
            clock=SimulationClock(events_from_bars("AAA",bars()));store2=PaperStore(Path(directory)/"paper.sqlite");restored=PaperTradingEngine(clock,store2,config,sectors={"AAA":"tech"});restored.restore();self.assertEqual(restored.orders["accepted"].status,OrderStatus.ACCEPTED);self.assertEqual(restored.orders["accepted"].filled_quantity,0);store2.close()

    def test_checkpoint_recovery_from_accepted_and_partial_state(self):
        with tempfile.TemporaryDirectory() as directory:
            config=PaperConfig(volume_participation=.01,maximum_position_fraction=1,maximum_sector_fraction=1,maximum_turnover=1,minimum_cash_reserve=0)
            engine,store=engine_for(directory,volumes=[100,100,100,100],config=config);engine.clock.start();engine.process_next();engine.submit_intent("recover","AAA",OrderSide.BUY,3,OrderType.MARKET,engine.clock.now);engine.process_next();self.assertEqual(engine.orders["recover"].status,OrderStatus.PARTIALLY_FILLED);store.close()
            events=events_from_bars("AAA",bars((100,101,102,103),[100]*4));clock=SimulationClock(events);store2=PaperStore(Path(directory)/"paper.sqlite");restored=PaperTradingEngine(clock,store2,config,sectors={"AAA":"tech"});restored.restore();self.assertEqual(restored.orders["recover"].filled_quantity,1);restored.clock.resume() if restored.clock.state is ClockState.PAUSED else None
            if restored.clock.state is ClockState.RUNNING:restored.run()
            self.assertEqual(restored.orders["recover"].filled_quantity,3);self.assertEqual(len(restored.fills),3);restored.reconcile();store2.close()

    def test_future_mutation_does_not_change_earlier_decisions_or_fills(self):
        with tempfile.TemporaryDirectory() as one,tempfile.TemporaryDirectory() as two:
            base=events_from_bars("AAA",bars((100,101,102,103)));mutated=list(base);late=mutated[-1];mutated[-1]=replace(late,bar=Bar(late.event_time,1000,1001,999,1000,late.bar.volume))
            signatures=[]
            for directory,events in ((one,base),(two,mutated)):
                engine,store=engine_for(directory,events=events);engine.clock.start();engine.process_next();engine.submit_intent("o","AAA",OrderSide.BUY,1,OrderType.MARKET,engine.clock.now);engine.process_next();engine.process_next();signatures.append([(fill.order_id,fill.event_id,fill.quantity,fill.price) for fill in engine.fills.values()]);store.close()
            self.assertEqual(signatures[0],signatures[1])

    def test_exports_are_deterministic_and_simulation_only(self):
        hashes=[]
        for _ in range(2):
            with tempfile.TemporaryDirectory() as directory:
                engine,store=engine_for(directory);engine.clock.start();engine.process_next();engine.submit_intent("o","AAA",OrderSide.BUY,1,OrderType.MARKET,engine.clock.now);engine.run();paths=export_paper_run(engine,Path(directory)/"exports")
                manifest=json.loads(paths["run_manifest"].read_text());self.assertTrue(manifest["simulation_only"]);self.assertIn("degraded_data_quality",manifest["interface_states"])
                with paths["simulated_orders"].open(newline="",encoding="utf-8") as handle:self.assertGreater(len(list(csv.DictReader(handle))),0)
                with paths["risk_approved_targets"].open(newline="",encoding="utf-8") as handle:self.assertEqual(len(list(csv.DictReader(handle))),1)
                hashes.append(manifest["export_sha256"]);store.close()
        self.assertEqual(hashes[0],hashes[1])

    def test_store_queries_are_bounded_and_schema_is_indexed(self):
        with tempfile.TemporaryDirectory() as directory:
            store=PaperStore(Path(directory)/"x.sqlite")
            with self.assertRaises(ValueError):store.rows("audit_events",limit=100001)
            now=datetime(2024,1,1,tzinfo=timezone.utc)
            for index in range(500):store.append("audit_events",str(index),now,{"index":index})
            self.assertEqual(len(store.rows("audit_events",offset=100,limit=50)),50);indexes=store.connection.execute("PRAGMA index_list(records)").fetchall();self.assertTrue(indexes);store.close()


if __name__=="__main__":unittest.main()
