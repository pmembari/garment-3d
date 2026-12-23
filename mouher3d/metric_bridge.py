"""Nerfstudio 1.1.5 console bridge: sampled real scalar events, no image writes."""
import json
import math
import time

def main():
    # Import the official training entrypoint first. base_config imports writer,
    # whose LocalWriter is referenced by base_config during initialization.
    from nerfstudio.scripts.train import entrypoint
    from nerfstudio.utils import writer
    import sys
    if sys.argv[1:] == ["--check"]:
        assert callable(entrypoint)
        assert callable(writer.write_out_storage)
        assert hasattr(writer, "EVENT_STORAGE")
        assert hasattr(writer, "LocalWriter")
        print("MOUHER METRIC BRIDGE READY", flush=True)
        return
    original = writer.write_out_storage
    latest = {}
    last = -float("inf")
    def emit():
        nonlocal last
        if not latest:return
        print("MOUHER_METRICS "+json.dumps({"time":time.time(),"metrics":latest},allow_nan=False),flush=True)
        last=time.monotonic()
    def sample():
        nonlocal last
        now=time.monotonic()
        due=now-last>=10
        for event in writer.EVENT_STORAGE:
            name=event["name"]
            if not isinstance(name,str):name=getattr(name,"value",str(name))
            typ=event["write_type"].value
            if typ=="write_scalar":
                if not due and name not in ("Train Loss",):continue
                pairs=[(name,event["event"])]
            elif typ=="write_scalar_dict" and name.startswith(("Train Metrics","Eval Images Metrics","Eval Metrics")):
                pairs=[(name+"/"+k,v) for k,v in event["event"].items()]
            else:continue
            for key,value in pairs:
                try:
                    v=float(value)
                    if math.isfinite(v):latest[key]={"value":v,"step":int(event["step"])}
                except (TypeError,ValueError,RuntimeError):pass
        if due:emit()
        # The tensorboard writer is enabled to activate evaluation; retain its events.
        original()
    writer.write_out_storage=sample
    try:entrypoint()
    finally:emit()

if __name__=="__main__":
    main()
