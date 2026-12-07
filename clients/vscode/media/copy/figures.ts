// The figures copy of the Track's texts (src/hypotrail/ml/tabular/journey/texts.json, panel.figures), ported from the
// companion's media/copy/figures.js at 4ef4925; test/journey-drawers.test.ts keeps it equal to the catalog. A template's
// parameters are filled by name.
((HT: HypotrailNamespace) => {
  HT.copy.figures = {
    "lookAt": "To answer, look at",
    "figuresOf": "The figures of this step",
    "noChart": "No chart for this point.",
    "reading": "Reading the figures...",
    "frames": {
      "structural": "◇ structural reading, without the target",
      "target": "◐ exploration of the target · a look, counted",
      "development": "◐ development evidence · out of fold, used to choose",
      "final": "● final evidence · measured once",
      "method": "◇ how the study is run · no result"
    },
    "quality": {
      "title": "Each column of the development rows: its range, its skewness, its missing cells",
      "columns": {
        "column": "Column",
        "range": "Range (low percentile, median, high percentile)",
        "skew": "Skewness",
        "missing": "Missing",
        "verdict": "Verdict"
      },
      "changed": "changed",
      "kept": "no change",
      "noVerdict": "The engine gives no verdict per column here: these are the figures the draft read.",
      "threshold": {
        "template": "bound {t}",
        "parameters": [
          "t"
        ]
      },
      "concl": {
        "parameters": [
          "changed",
          "n"
        ],
        "variants": {
          "with_changes": "The draft changes {changed}; the other {n} columns keep the fixed preparation, on the same figures.",
          "without_changes": "No column is changed: the {n} columns keep the fixed preparation, on the same figures."
        }
      },
      "rows": {
        "template": "{n} development rows, the target not read",
        "parameters": [
          "n"
        ]
      },
      "category": "category",
      "indicator": "The draft also adds an indicator column of the missing cells, for the columns that have some."
    },
    "residuals": {
      "scatterTitle": {
        "template": "Observed against predicted, out of fold · {model}",
        "parameters": [
          "model"
        ]
      },
      "x": "predicted",
      "y": "observed",
      "diagonal": "perfect prediction",
      "sample": {
        "template": "{shown} of the {n} development rows, evenly spaced in prediction order.",
        "parameters": [
          "shown",
          "n"
        ]
      },
      "byFeature": {
        "template": "Mean residual by {column} · {model}",
        "parameters": [
          "column",
          "model"
        ]
      },
      "bias": {
        "template": "Mean residual of {model}: {value}; above zero, the model predicts too low on average.",
        "parameters": [
          "model",
          "value"
        ]
      },
      "bend": "A residual that changes sign along a column is a curve the linear model misses."
    },
    "budget": {
      "title": "Trial budget",
      "line": {
        "template": "{used} of {max} variants used",
        "parameters": [
          "used",
          "max"
        ]
      },
      "why": "Each variant tried on the same rows is one more chance of a good figure by luck: the budget bounds it."
    },
    "perFold": {
      "title": {
        "template": "{metric} of each configuration, fold by fold (dots) and their mean (ring)",
        "parameters": [
          "metric"
        ]
      },
      "reading": "One row per configuration: each dot is one time-ordered fold, the ring the mean over the folds. The spread of the dots is what the folds say about the noise.",
      "numbers": "The figures as a table",
      "mean": "mean"
    },
    "intervalKind": {
      "bootstrap": {
        "template": " (bootstrap interval, {level})",
        "parameters": [
          "level"
        ]
      },
      "oneSe": " (mean ± one standard error over the folds)"
    },
    "diagrams": {
      "partition": {
        "title": "How the rows are split",
        "development": {
          "template": "{n} development rows",
          "parameters": [
            "n"
          ]
        },
        "sealed": {
          "template": "{n} final-test rows, sealed",
          "parameters": [
            "n"
          ]
        },
        "opened": {
          "template": "{n} final-test rows, read once",
          "parameters": [
            "n"
          ]
        },
        "methods": {
          "quantile_stratified": "drawn at random within quantiles, so the sealed rows look like the others"
        },
        "reading": "The sealed rows are set aside at creation: no chart, no model and no choice reads them until the final test is opened once, in the chat."
      },
      "folds": {
        "title": {
          "parameters": [
            "ordered"
          ],
          "variants": {
            "ordered": "Cross-validation: the development rows in time-ordered blocks",
            "unordered": "Cross-validation: the development rows in blocks"
          }
        },
        "block": {
          "template": "fold {i}",
          "parameters": [
            "i"
          ]
        },
        "reading": "Each block is predicted by a model fitted on the other blocks, later years included; every development row is predicted once, out of fold.",
        "span": {
          "template": "{lo} to {hi}",
          "parameters": [
            "lo",
            "hi"
          ]
        }
      },
      "pipeline": {
        "title": "The preparation, learnt inside each fold",
        "steps": {
          "column": "columns",
          "impute": "missing cells",
          "transform": "log, cap, grouping",
          "model": "model"
        },
        "columnText": "the columns kept",
        "modelText": "fitted on the other folds",
        "log": {
          "template": "log: {cols}",
          "parameters": [
            "cols"
          ]
        },
        "caps": {
          "template": "cap: {cols}",
          "parameters": [
            "cols"
          ]
        },
        "indicator": "an indicator of missing cells",
        "none": "no change",
        "reading": "Each fold learns its preparation on the rows of the other folds only, then applies it to the rows it predicts: the predicted rows never shape their own preparation."
      },
      "oneSe": {
        "title": {
          "template": "The one-standard-error rule on {metric}",
          "parameters": [
            "metric"
          ]
        },
        "band": "best + one standard error",
        "best": "best",
        "picked": "kept: the simplest inside the band",
        "reading": "The configurations whose mean lies inside the band cannot be told apart from the best on these folds; the rule keeps the simplest of them. It is a rule of the tool, not your decision."
      },
      "ledger": {
        "title": "Exposure ledger: when the target was looked at",
        "look": "a look at the target",
        "opening": "the final test opened",
        "now": "now",
        "revision": {
          "template": "revision {r}",
          "parameters": [
            "r"
          ]
        },
        "reading": "Every look at the target is counted; the final test is opened once. Changing the split later does not make what was seen unseen.",
        "none": "No look at the target recorded yet."
      }
    },
    "devFinal": {
      "title": "Development and final test, side by side",
      "configuration": "Configuration",
      "development": "Development (out of fold, used to choose)",
      "final": "Final test (read once)",
      "difference": {
        "template": "Difference: {chosen} minus the reference",
        "parameters": [
          "chosen"
        ]
      },
      "criterion": "Your success criterion",
      "notMeasured": "not measured: the final test measures only the chosen model",
      "chosen": "chosen",
      "chart": {
        "template": "{metric} with its interval, development (◐) and final test (●), on one scale",
        "parameters": [
          "metric"
        ]
      },
      "bound": "the criterion's bound on the final test",
      "met": "met",
      "notMet": "not met",
      "uncertain": "uncertain",
      "criterionCell": {
        "template": "error at most {bound}: {verdict}",
        "parameters": [
          "bound",
          "verdict"
        ]
      }
    },
    "conclusionParts": {
      "establishes": "What the study establishes",
      "notEstablish": "What it does not establish",
      "next": "And after"
    },
    "after": {
      "handoffLead": "The handoff pack collects your decisions, the cited results and the limits for a reviewer.",
      "handoffWhere": "You choose a parent folder; the files written are listed in the Deliverables drawer."
    },
    "whatif": {
      "open": "Open What if? in a wide tab",
      "calm": "A preview on figures already computed: nothing is recorded.",
      "residualTitle": "Residual explorer",
      "largestTitle": {
        "template": "The largest errors · {model}",
        "parameters": [
          "model"
        ]
      },
      "largestColumns": {
        "row": "row",
        "observed": "observed",
        "predicted": "predicted",
        "residual": "residual"
      },
      "configuration": "Configuration",
      "noDiagnostics": "No diagnostics registered yet: the residual explorer appears once the models are diagnosed.",
      "byYearMissing": "No chart by model year: the diagnostics register no residual by that column."
    },
    "running": "Computing, started from the chat. The result will appear here; nothing to answer yet.",
    "runningWhat": {
      "template": "Computing: {what}.",
      "parameters": [
        "what"
      ]
    },
    "limits": {
      "prediction_time": "Nothing is measured yet: the moment of the prediction fixes which columns may be used.",
      "feature_availability": "Nothing is measured yet: a column known only after the prediction would leak the answer.",
      "split": "Nothing is measured yet: the split decides which rows will judge the models.",
      "success_criterion": "No model is seen yet: the criterion is fixed before any figure of a model.",
      "structural_eda": "This check reads the development rows without the target: it is not a look at the answer.",
      "preprocessing": "The preparation rests on the structure of the development rows, not on the target.",
      "train_eda": "These charts read the target of the development rows: every look is counted.",
      "final_test": "The final test is read once, for the chosen model: it judges the choice, it does not make it.",
      "conclusion": "The final test establishes how the chosen model did on rows it never saw; it does not establish future performance or a cause."
    },
    "fallbackHeadlines": {
      "discover_data": {
        "parameters": [
          "rows",
          "dev",
          "sealed"
        ],
        "variants": {
          "with_rows": "{rows} rows read: {dev} to develop, {sealed} sealed for the final test.",
          "without_rows": "The data card was read."
        }
      },
      "structural_eda": "The structure of the development rows was checked.",
      "train_eda": "The target was explored on the development rows.",
      "models": "The reference and the candidate model were fitted and compared out of fold.",
      "default": "Done."
    },
    "decidedBy": {
      "own": "decided by you",
      "automatic": "recorded by the automatic mode",
      "delegated": "delegated to the assistant"
    },
    "decision": "Decision: ",
    "figuresInPath": "Its figures"
  };
})(Hypotrail);
