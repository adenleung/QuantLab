"""Machine-readable Phase 7 research manifest."""
from __future__ import annotations

import hashlib,json,platform
from datetime import datetime,timezone
from pathlib import Path
from typing import Any,Mapping

import numpy as np


def sha256(path:str|Path)->str:
    digest=hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda:handle.read(1024*1024),b""):digest.update(chunk)
    return digest.hexdigest().upper()


def write_manifest(path:str|Path,*,seed:int,configuration:Mapping[str,Any],hypotheses:list[str],folds:list[Mapping[str,Any]],
                   exports:Mapping[str,Path],warnings:list[str],limitations:list[str],conclusion:str,survived:bool,
                   input_hashes:Mapping[str,str]|None=None,test_result:str|None=None)->dict[str,Any]:
    content={"project_version":"0.1.0-phase7","python_version":platform.python_version(),"dependency_versions":{"numpy":np.__version__},
             "run_timestamp":datetime.now(timezone.utc).isoformat(),"deterministic_seed":seed,"input_file_hashes":dict(input_hashes or {}),
             "configuration":dict(configuration),"declared_hypotheses":hypotheses,"attempted_configuration_count":len(hypotheses),
             "fold_boundaries":folds,"purge":configuration.get("purge"),"embargo":configuration.get("embargo"),
             "cost_assumptions":{"transaction_cost_bps":configuration.get("transaction_cost_bps"),"slippage_bps":configuration.get("slippage_bps")},
             "export_filenames":{key:str(value) for key,value in exports.items()},"export_sha256":{key:sha256(value) for key,value in exports.items()},
             "test_suite_result":test_result,"warnings":warnings,"limitations":limitations,"headline_conclusion":conclusion,
             "any_hypothesis_survived_correction":survived,"no_live_trading_capability_used":True}
    output=Path(path);output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(content,indent=2,sort_keys=True),encoding="utf-8")
    return content
