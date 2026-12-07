// Application entry point. Add scripts here as the project grows.
"use strict";

const sampleUsers = [
  { id: 1, name: "Alice Johnson", email: "alice@example.com", role: "Admin" },
  { id: 2, name: "Bob Smith", email: "bob@example.com", role: "Editor" },
  { id: 3, name: "Carol Davis", email: "carol@example.com", role: "Viewer" },
  { id: 4, name: "David Lee", email: "david@example.com", role: "Editor" },
];

function renderUserTable() {
  const tbody = document.getElementById("user-table-body");
  if (!tbody) {
    return;
  }

  sampleUsers.forEach(function (user) {
    const tr = document.createElement("tr");
    [user.id, user.name, user.email, user.role].forEach(function (value) {
      const td = document.createElement("td");
      td.textContent = String(value);
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });
}

document.addEventListener("DOMContentLoaded", renderUserTable);
