// The What if? copy of the Track's texts (src/hypotrail/ml/tabular/journey/texts.json, panel.whatif), ported from the
// companion's media/copy/whatif.js at 4ef4925; test/journey-whatif.test.ts keeps it equal to the catalog. A template's
// parameters are filled by name.
((HT: HypotrailNamespace) => {
  HT.copy.whatif = {
    "common": {
      "bannerStrong": "Experiment, not adopted.",
      "bannerRest": " Nothing here changes the study. Computed from saved predictions; no model is refitted.",
      "reading": "Reading the saved evaluation...",
      "updating": "Updating...",
      "loadError": "The What if? data could not be read.",
      "retry": "Retry",
      "draftOnly": "What the agent would propose",
      "readingDraft": "Reading the engine's draft...",
      "proposeHint": "Copies a question for the chat. The agent proposes it there, and you answer in the chat.",
      "oneSide": "On these rows the interval stays on one side of zero.",
      "includesZero": "The interval includes zero: on these rows the difference could be chance.",
      "bootstrap": {
        "template": "Paired bootstrap, {replicates} replicates, {level} level.",
        "parameters": [
          "replicates",
          "level"
        ]
      }
    },
    "regression": {
      "modelTitle": "Model",
      "fits": {
        "fit.linear": "linear model",
        "fit.baseline": "mean baseline",
        "fit.variant": "variant model",
        "fit.variant:2": "second variant model",
        "fit.variant:3": "third variant model"
      },
      "variantFit": "variant model",
      "families": {
        "linear": "linear",
        "ebm": "Explainable Boosting Machine",
        "hgb": "histogram gradient boosting"
      },
      "familyFit": {
        "template": "{name} ({family})",
        "parameters": [
          "name",
          "family"
        ]
      },
      "errorTitle": {
        "template": "Error on {description} · {n} validation rows",
        "parameters": [
          "description",
          "n"
        ]
      },
      "validationRows": "the validation rows",
      "maeTitle": "MAE with its interval",
      "differenceTitle": "Paired difference of MAE",
      "differenceRow": {
        "template": "{candidate} − {reference}",
        "parameters": [
          "candidate",
          "reference"
        ]
      },
      "residualSummary": "Residual summary",
      "residualTitle": {
        "template": "Residuals of the {label}, validation rows",
        "parameters": [
          "label"
        ]
      },
      "residualCaption": "Residual = observed − predicted; a positive residual means the model predicted too low.",
      "biasTitle": {
        "template": "Bias by {column}",
        "parameters": [
          "column"
        ]
      },
      "biasChart": {
        "template": "Mean residual of the {label} by {column}, validation rows",
        "parameters": [
          "column",
          "label"
        ]
      },
      "biasNote": "mean residual = observed − predicted",
      "allPositive": "Every group is positive: the model predicts these rows too low on average.",
      "allNegative": "Every group is negative: the model predicts these rows too high on average.",
      "small": "small",
      "noEvaluation": "The engine has not compared the models yet. The agent compares them in the chat.",
      "propose": "Ask the agent to propose this model",
      "notEvaluated": "The engine has not evaluated this model yet, so the agent cannot propose it yet.",
      "askProposeQuestion": {
        "template": "Could you propose adopting the {model} ({slot})? I looked at it in What if?, and I will answer your proposal in the chat.",
        "parameters": [
          "model",
          "slot"
        ]
      },
      "askAbout": {
        "template": "model {model}",
        "parameters": [
          "model"
        ]
      }
    }
  };
})(Hypotrail);
