//! What reaches the terminal.

use std::io::IsTerminal as _;

use anchor_engine::{Progress, Result, Step};
use anstyle::{AnsiColor, Style};
use serde::Serialize;

pub const BOLD: Style = Style::new().bold();
pub const DIM: Style = Style::new().dimmed();
pub const GREEN: Style = AnsiColor::Green.on_default();
pub const YELLOW: Style = AnsiColor::Yellow.on_default();
pub const RED: Style = AnsiColor::Red.on_default();

pub fn paint(style: Style, text: impl std::fmt::Display) -> String {
    format!("{style}{text}{style:#}")
}

#[derive(Debug, Clone, Copy)]
pub struct Ui {
    pub json: bool,
}

impl Ui {
    /// The result of a command: JSON for programs, or the lines `readable` prints.
    pub fn result(&self, value: &impl Serialize, readable: impl FnOnce()) -> Result<()> {
        if self.json {
            anstream::println!("{}", serde_json::to_string_pretty(value)?);
        } else {
            readable();
        }
        Ok(())
    }

    pub fn note(&self, text: impl std::fmt::Display) {
        if !self.json {
            anstream::eprintln!("{text}");
        }
    }

    pub fn warn(&self, text: impl std::fmt::Display) {
        // Also with --json: a program that reads the result may be read by a person.
        anstream::eprintln!("{} {text}", paint(YELLOW, "!"));
    }

    /// One line for each step of a build. On a terminal the line of the step counts up.
    pub fn progress(&self, p: Progress) {
        if self.json {
            return;
        }
        let name = step(p.step);
        let whole = p.done >= p.total;
        if std::io::stderr().is_terminal() {
            let count = if p.total > 1 { format!(" {}/{}", p.done, p.total) } else { String::new() };
            let mark = if whole { paint(GREEN, "✔") } else { paint(DIM, "…") };
            anstream::eprint!("\r\x1b[2K{mark} {name}{count}{}", if whole { "\n" } else { "" });
        } else if whole {
            anstream::eprintln!("{name}");
        }
    }
}

fn step(step: Step) -> &'static str {
    match step {
        Step::Catalog => "Reading tables and keys",
        Step::Documents => "Opening the documents",
        Step::Domains => "Looking for parts with words of their own",
        Step::Reading => "Reading what the documents say",
        Step::Definitions => "Settling the definitions",
        Step::Terms => "Explaining the tables",
        Step::Relationships => "Naming the relationships",
        Step::Rules => "Checking which rules still hold",
        Step::Metrics => "Writing the measures",
        Step::Checks => "Trying each query on the database",
    }
}
