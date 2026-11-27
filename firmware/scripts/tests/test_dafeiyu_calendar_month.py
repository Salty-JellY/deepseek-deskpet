"""Check the firmware's Gregorian calculations against Python's calendar oracle."""
import calendar
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = r'''
#include <cassert>
#include <iostream>
#include "calendar_month.h"

int main() {
    using dafeiyu::CalendarMonth;
    const char* bad_months[] = {"", "2026-1", "2026-00", "2026-13", "2026/11",
                                "202x-11", "1969-12", "2026-11junk", "2026- 1"};
    assert(!CalendarMonth::Parse(nullptr).IsValid());
    for (const char* text : bad_months) {
        assert(!CalendarMonth::Parse(text).IsValid());
    }
    const CalendarMonth leap = CalendarMonth::Parse("2000-02");
    assert(leap.ParseDay("2000-02-29") == 29);
    assert(leap.ParseDay("2000-02-30") == 0);
    assert(leap.ParseDay("2000-03-01") == 0);
    assert(leap.ParseDay("2000-02-00") == 0);
    assert(leap.ParseDay("2000-02-1x") == 0);
    assert(leap.ParseDay("2000-02-01extra") == 0);
    assert(leap.ParseDay("2000/02-01") == 0);
    assert(leap.ParseDay(nullptr) == 0);
    assert(CalendarMonth::Parse("2100-02").ParseDay("2100-02-29") == 0);
    assert(CalendarMonth::Parse("2026-11").ParseDay("2026-11-31") == 0);
    assert(CalendarMonth::Parse("2026-12").ParseDay("2026-12-31") == 31);

    auto month = CalendarMonth::Parse("2026-12");
    assert(month.Shift(1) && month == CalendarMonth::Parse("2027-01"));
    assert(month.Shift(-1) && month == CalendarMonth::Parse("2026-12"));
    assert(!month.Shift(2) && month == CalendarMonth::Parse("2026-12"));
    month = CalendarMonth::Parse("1970-01");
    assert(!month.Shift(-1) && month == CalendarMonth::Parse("1970-01"));
    month = CalendarMonth::Parse("9999-12");
    assert(!month.Shift(1) && month == CalendarMonth::Parse("9999-12"));
    assert(CalendarMonth{}.Days() == 0);

    for (int year = 1970; year <= 2400; ++year) {
        for (int m = 1; m <= 12; ++m) {
            const CalendarMonth value = {year, m};
            std::cout << year << ' ' << m << ' ' << value.MondayOffset() << ' '
                      << value.Days() << '\n';
        }
    }
}
'''


class CalendarMonthTests(unittest.TestCase):
    def test_gregorian_layout_and_snapshot_date_validation(self):
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("native g++ is required for firmware calendar checks")
        include = Path(__file__).resolve().parents[2] / "main" / "ui"
        with tempfile.TemporaryDirectory(prefix="deskpet-calendar-") as temp:
            source = Path(temp) / "calendar_check.cc"
            executable = Path(temp) / "calendar_check.exe"
            source.write_text(SOURCE, encoding="utf-8")
            subprocess.run(
                [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(include),
                 str(source), "-o", str(executable)],
                check=True, capture_output=True, text=True,
            )
            result = subprocess.run([str(executable)], check=True, capture_output=True, text=True)
        actual = [tuple(map(int, line.split())) for line in result.stdout.splitlines()]
        expected = [
            (year, month, *calendar.monthrange(year, month))
            for year in range(1970, 2401)
            for month in range(1, 13)
        ]
        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
