#!/usr/bin/env python3
"""Turn openshift/api's openapi.json into standalone JSON schemas for kubeconform.

Usage: openshift_schemas.py <openapi.json> <output-dir>
Writes <output-dir>/<group>/<kind>_<version>.json
"""
import json, pathlib, sys

PREFIX = "com.github.openshift.api."
spec, out = sys.argv[1], pathlib.Path(sys.argv[2])
defs = json.load(open(spec))["definitions"]

def fix(node):
    """Convert Swagger 2 quirks into JSON Schema and reject unknown fields."""
    if isinstance(node, list):
        return [fix(n) for n in node]
    if not isinstance(node, dict):
        return node
    node = {k: fix(v) for k, v in node.items() if k != "description"}
    if node.get("format") == "int-or-string":
        return {"oneOf": [{"type": "string"}, {"type": "integer"}]}
    if isinstance(node.get("properties"), dict):
        node.setdefault("additionalProperties", False)
    return node

clean = {name: fix(d) for name, d in defs.items()}
clean["io.k8s.apimachinery.pkg.api.resource.Quantity"] = {"type": ["string", "number"]}
clean["io.k8s.apimachinery.pkg.apis.meta.v1.Time"] = {"type": ["string", "null"]}

def refs(node):
    if isinstance(node, dict):
        if "$ref" in node:
            yield node["$ref"].split("/")[-1]
        for v in node.values():
            yield from refs(v)
    elif isinstance(node, list):
        for v in node:
            yield from refs(v)

count = 0
for name, schema in list(clean.items()):
    if not name.startswith(PREFIX):
        continue
    parts = name[len(PREFIX):].split(".")
    if len(parts) != 3 or not {"apiVersion", "kind", "metadata"} <= schema.get("properties", {}).keys():
        continue
    group, version, kind = parts
    needed, todo = set(), list(refs(schema))
    while todo:
        ref = todo.pop()
        if ref not in needed:
            needed.add(ref)
            # The spec has a few dangling refs; treat those as "anything goes".
            todo += refs(clean.setdefault(ref, {}))
    root = dict(schema, definitions={n: clean[n] for n in sorted(needed)})
    # Status is server-populated; never require it in source manifests.
    root["required"] = [r for r in root.get("required", []) if r != "status"]
    if not root["required"]:
        del root["required"]
    path = out / f"{group}.openshift.io" / f"{kind.lower()}_{version}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(root))
    count += 1

if not count:
    sys.exit("No schemas generated; has the openapi.json layout changed?")
print(f"Generated {count} OpenShift schemas in {out}")
