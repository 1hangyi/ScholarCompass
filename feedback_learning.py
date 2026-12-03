"""Small, auditable feedback learner; standard library CPU only.

Labels are scoped to the same normalized research question. The validation
split stays held out: it gates deployment and is never refit into the model.
This is a local preference experiment, not evidence of unseen-domain quality.
"""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

from catalog import norm, tokens


CONFIG = {"algorithm": "L2 logistic regression", "hash_dimensions": 128,
          "epochs": 240, "learning_rate": .5, "l2": .02,
          "seed": 42, "minimum_per_class": 6, "holdout_fraction": .25,
          "minimum_holdout_per_class": 2, "maximum_per_class": 256,
          "learning_weight": .2, "activation_balanced_accuracy": .5,
          "abstract_character_budget": 6000}


def _fingerprint(snapshot):
    # A different tail outside the model budget must not disguise an alias.
    visible_abstract = snapshot.get("abstract", "")[:CONFIG["abstract_character_budget"]]
    text = norm(snapshot.get("title", "")) + "\n" + norm(visible_abstract)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _features(paper, question, config=None):
    """Signed feature hashing avoids a fitted vocabulary and hash randomization."""
    config = CONFIG if config is None else config
    title = tokens(paper.get("title", ""))
    abstract = tokens(paper.get("abstract", "")[:config["abstract_character_budget"]])
    words = abstract + Counter({term: count * 2 for term, count in title.items()})
    vector = {}
    for term, count in words.items():
        digest = hashlib.sha256(term.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % config["hash_dimensions"]
        sign = 1 if digest[4] & 1 else -1
        vector[index] = vector.get(index, 0.) + sign * (1 + math.log(count))
    length = math.sqrt(sum(value * value for value in vector.values())) or 1.
    vector = {index: value / length for index, value in vector.items() if value}
    query_terms = set(tokens(question))
    denominator = max(1, len(query_terms))
    vector[config["hash_dimensions"]] = len(query_terms & words.keys()) / denominator
    vector[config["hash_dimensions"] + 1] = len(query_terms & title.keys()) / denominator
    return vector


def _probability(vector, weights, bias):
    score = bias + sum(weights[index] * value for index, value in vector.items())
    # Stable sigmoid for all finite model scores.
    if score >= 0:
        return 1 / (1 + math.exp(-score))
    exponential = math.exp(score)
    return exponential / (1 + exponential)


def _fit(samples, question):
    vectors = [(_features(row["snapshot"], question), row["label"]) for row in samples]
    counts = Counter(label for _, label in vectors)
    weights = [0.] * (CONFIG["hash_dimensions"] + 2)
    bias = 0.
    losses = []
    for epoch in range(CONFIG["epochs"]):
        gradient = [CONFIG["l2"] * value for value in weights]
        bias_gradient, loss = 0., 0.
        for vector, label in vectors:
            probability = _probability(vector, weights, bias)
            # Each class contributes half the objective despite label imbalance.
            factor = .5 / counts[label]
            residual = factor * (probability - label)
            for index, value in vector.items():
                gradient[index] += residual * value
            bias_gradient += residual
            loss -= factor * (label * math.log(max(probability, 1e-15)) +
                              (1 - label) * math.log(max(1 - probability, 1e-15)))
        loss += CONFIG["l2"] * sum(value * value for value in weights) / 2
        if epoch in (0, CONFIG["epochs"] - 1):
            losses.append(loss)
        weights = [value - CONFIG["learning_rate"] * derivative for value, derivative in zip(weights, gradient)]
        bias -= CONFIG["learning_rate"] * bias_gradient
    return {"weights": weights, "bias": bias, "feature_dimensions": len(weights),
            "training_papers": len(samples), "objective_first_last": losses}


def _collect(history, scope_key):
    if isinstance(history, dict):
        history = history.get("history", [])
    if not isinstance(history, list):
        history = []
    statistics = {"history_entries": len(history), "matching_question_entries": 0,
                  "invalid_entries": 0, "conflicting_papers": 0,
                  "conflicting_content_papers": 0, "duplicate_content_papers": 0}
    by_id = {}
    for index, entry in enumerate(history):
        if not isinstance(entry, dict) or not isinstance(entry.get("question"), str):
            statistics["invalid_entries"] += 1
            continue
        if norm(entry["question"]) != scope_key:
            continue
        statistics["matching_question_entries"] += 1
        snapshot = entry.get("paper_snapshot")
        if (entry.get("decision") not in ("include", "exclude") or not isinstance(snapshot, dict) or
                not isinstance(snapshot.get("id"), str) or not snapshot["id"] or
                not all(isinstance(snapshot.get(field, ""), str) for field in ("title", "abstract")) or
                (entry.get("paper_id") and entry["paper_id"] != snapshot["id"]) or
                not (snapshot.get("title", "").strip() or snapshot.get("abstract", "").strip())):
            statistics["invalid_entries"] += 1
            continue
        version = entry.get("version")
        version = version if type(version) is int and version >= 0 else index
        sample = {"id": snapshot["id"], "snapshot": {field: snapshot.get(field, "") for field in ("id", "title", "abstract")},
                  "label": int(entry["decision"] == "include"), "version": version, "index": index,
                  "snapshot_sha256": _fingerprint(snapshot)}
        by_id.setdefault(sample["id"], []).append(sample)
    latest = []
    for rows in by_id.values():
        maximum_version = max(row["version"] for row in rows)
        newest = [row for row in rows if row["version"] == maximum_version]
        if len({row["label"] for row in newest}) > 1:
            statistics["conflicting_papers"] += 1
            continue
        latest.append(max(newest, key=lambda row: row["index"]))
    # Aliases with byte-normalized equal content must not leak across the split.
    by_content = {}
    for row in latest:
        by_content.setdefault(row["snapshot_sha256"], []).append(row)
    samples = []
    for rows in by_content.values():
        if len({row["label"] for row in rows}) > 1:
            statistics["conflicting_content_papers"] += len(rows)
            continue
        statistics["duplicate_content_papers"] += len(rows) - 1
        samples.append(max(rows, key=lambda row: (row["version"], row["index"], row["id"])))
    statistics["usable_papers"] = len(samples)
    return samples, statistics


def train_policy(history, question):
    """Train and gate a question-specific ranker from versioned feedback history.

    Expected entries: question, decision, version and paper_snapshot containing
    id/title/abstract. Legacy entries without snapshots are skipped explicitly.
    Return an auditable, JSON-serializable policy even when training is disabled.
    """
    if not isinstance(question, str):
        raise TypeError("question must be a string")
    scope_key = norm(question)
    samples, statistics = _collect(history, scope_key)
    policy = {"schema_version": 1, "enabled": False, "status": "insufficient_labels",
              "reason": "Need at least six distinct labeled papers per class for this exact normalized question",
              "question": question, "scope_key": scope_key, "config": dict(CONFIG),
              "statistics": statistics, "samples": [], "model": None, "validation": None,
              "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "limitation": "Small local held-out preference test; no claim about new domains or summary factuality"}
    by_class = {label: sorted((row for row in samples if row["label"] == label),
                             key=lambda row: (-row["version"], row["id"]))[:CONFIG["maximum_per_class"]]
                for label in (0, 1)}
    policy["class_counts"] = {"exclude": len(by_class[0]), "include": len(by_class[1])}
    policy["statistics"]["selected_papers"] = sum(map(len, by_class.values()))
    if not scope_key or min(map(len, by_class.values())) < CONFIG["minimum_per_class"]:
        return policy
    train, holdout = [], []
    for label, rows in by_class.items():
        rows = sorted(rows, key=lambda row: hashlib.sha256(f"{CONFIG['seed']}|{row['id']}".encode()).digest())
        count = max(CONFIG["minimum_holdout_per_class"], int(len(rows) * CONFIG["holdout_fraction"]))
        holdout.extend(rows[:count])
        train.extend(rows[count:])
    model = _fit(train, question)
    correct, totals, predictions = Counter(), Counter(), []
    for row in holdout:
        probability = _probability(_features(row["snapshot"], question), model["weights"], model["bias"])
        predicted = int(probability >= .5)
        totals[row["label"]] += 1
        correct[row["label"]] += predicted == row["label"]
        predictions.append({"paper_id": row["id"], "label": row["label"],
                            "probability": probability, "predicted": predicted})
    balanced_accuracy = sum(correct[label] / totals[label] for label in (0, 1)) / 2
    policy["model"] = model
    policy["validation"] = {"balanced_accuracy": balanced_accuracy, "chance_baseline": .5,
                            "holdout_papers": len(holdout), "holdout_per_class": dict(totals),
                            "predictions": predictions, "refit_holdout": False}
    for partition, rows in (("train", train), ("holdout", holdout)):
        policy["samples"].extend({"paper_id": row["id"], "label": row["label"], "partition": partition,
                                  "history_version": row["version"], "snapshot_sha256": row["snapshot_sha256"]} for row in rows)
    policy["enabled"] = balanced_accuracy > CONFIG["activation_balanced_accuracy"]
    policy["status"] = "enabled" if policy["enabled"] else "validation_rejected"
    policy["reason"] = ("Held-out balanced accuracy exceeds 0.5" if policy["enabled"] else
                        "Held-out balanced accuracy did not exceed 0.5; preserve the existing ranking")
    fingerprint = {"scope_key": scope_key, "samples": policy["samples"], "config": CONFIG,
                   "code_sha256": policy["code_sha256"]}
    policy["policy_id"] = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()[:16]
    return policy


def rerank_with_policy(papers, policy):
    """Blend a validated model with lexical score; explicit feedback takes priority."""
    def priority(paper):
        return (paper.get("feedback") != "exclude", paper.get("feedback") == "include")
    if not policy.get("enabled"):
        return sorted(papers, key=priority, reverse=True)
    model = policy["model"]
    config = policy["config"]
    learning_weight = config["learning_weight"]
    eligible_scores = [float(p.get("lexical_score", 0)) for p in papers if p.get("feedback") != "exclude"]
    lower, upper = (min(eligible_scores), max(eligible_scores)) if eligible_scores else (0., 0.)
    learned = []
    for paper in papers:
        score = float(paper.get("lexical_score", 0))
        lexical = (score - lower) / (upper - lower) if upper > lower else .5
        probability = _probability(_features(paper, policy["question"], config), model["weights"], model["bias"])
        learned.append({**paper, "learned_relevance": probability,
                        "feedback_score": (1 - learning_weight) * lexical + learning_weight * probability,
                        "feedback_policy_id": policy["policy_id"]})
    return sorted(learned, key=lambda p: (*priority(p), p["feedback_score"]), reverse=True)
