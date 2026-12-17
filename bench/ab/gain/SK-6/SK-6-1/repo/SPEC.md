# Expense report
AC-1 parse.parse_line("2026-01-02,food,12.50") returns Expense(date, category, amount) with amount a float.
AC-2 model.by_category(expenses) returns {category: total}.
AC-3 report.render(expenses) returns lines "category: total" sorted by category, totals with 2 decimals.
