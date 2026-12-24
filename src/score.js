/* The two ways to grade a feed, the same as checker/score.py. */
(function (root) {
  "use strict";
  const checksPassed = (errors, rows, checks) => 100 - (100 * errors) / (rows * checks);
  const goodRows = (broken, rows) => 100 - (100 * broken) / rows;
  const grade = (score) => (score >= 99 ? "healthy" : score >= 97.5 ? "warning" : "critical");
  root.Score = { checksPassed, goodRows, grade };
  if (typeof module !== "undefined") module.exports = root.Score;
})(typeof window !== "undefined" ? window : globalThis);
