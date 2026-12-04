// The names of the fits, of the reference and of the measures from the Track's texts
// (src/hypotrail/ml/tabular/journey/texts.json, panel.evidence), as the companion's media/copy/evidence.js at 4ef4925 gave
// them to its figures; the rest of that copy is not ported. test/journey-drawers.test.ts keeps them equal to the catalog.
((HT: HypotrailNamespace) => {
  HT.copy.evidence = {
    "fits": {
      "fit.linear": "linear model",
      "fit.variant": "variant",
      "fit.variant:2": "second variant",
      "fit.variant:3": "third variant"
    },
    "reference": {
      "regression": "reference (predict the mean)"
    },
    "measures": {
      "mae": "MAE",
      "rmse": "RMSE"
    }
  };
})(Hypotrail);
