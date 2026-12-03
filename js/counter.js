// Counter page: increments the displayed count by 1 on each click.
"use strict";

const countEl = document.getElementById("count");
const incrementBtn = document.getElementById("increment");

incrementBtn.addEventListener("click", function () {
  countEl.textContent = Number(countEl.textContent) + 1;
});
