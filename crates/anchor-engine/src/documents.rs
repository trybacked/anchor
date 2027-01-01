//! Files as text: pages, slides, sheets and headed parts, so that every quote has a place.

use std::io::{Cursor, Read as _};
use std::path::Path;
use std::sync::LazyLock;

use crate::error::{Error, Kind, Result};
use calamine::{Data, Reader as _};
use quick_xml::events::Event;
use regex::Regex;
use serde::{Deserialize, Serialize};
use sha2::{Digest as _, Sha256};

use crate::naming::slug;

/// Text kept for each document.
const MAX_CHARS: usize = 2_000_000;
const MAX_BYTES: usize = 32 * 1024 * 1024;
/// A compressed file cannot expand beyond this.
const MAX_XML: u64 = 64 * 1024 * 1024;
const MAX_PAGES: usize = 600;
const SHEET_ROWS: usize = 2000;
/// With fewer characters than this on each page, a PDF is a picture of a document.
const SCANNED: usize = 40;

/// What people can give, as extensions.
pub const EXTENSIONS: [&str; 17] = [
    "pdf", "docx", "pptx", "xlsx", "xlsm", "xls", "ods", "md", "markdown", "html", "htm", "txt", "rst", "csv", "tsv",
    "json", "yaml",
];

/// A page, a slide, a sheet, or what follows a heading.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Section {
    pub text: String,
    pub title: Option<String>,
    pub page: Option<u32>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Document {
    /// What the ontology cites.
    pub id: String,
    pub name: String,
    pub media_type: &'static str,
    pub sha256: String,
    pub sections: Vec<Section>,
    pub pages: Option<u32>,
    pub truncated: bool,
}

fn bad(name: &str, it: &str, en: &str) -> Error {
    Error::said(Kind::Invalid, format!("{name}: {it}"), format!("{name}: {en}"))
}

impl Document {
    /// Reads a file of this computer.
    pub fn open(path: &Path) -> Result<Self> {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        Self::read(&name, &std::fs::read(path)?)
    }

    /// Extracts the text of a file. Nothing of it is trusted: every size has a limit.
    pub fn read(name: &str, bytes: &[u8]) -> Result<Self> {
        if bytes.is_empty() {
            return Err(bad(name, "il file è vuoto.", "the file is empty."));
        }
        if bytes.len() > MAX_BYTES {
            return Err(Error::FileTooLarge { limit_mb: (MAX_BYTES / 1024 / 1024) as u64 });
        }
        let extension = name.rsplit_once('.').map(|(_, e)| e.to_lowercase()).unwrap_or_default();
        let broken = || bad(name, "il file è danneggiato o protetto.", "the file is damaged or protected.");
        let mut pages = None;
        let (media_type, sections) = match extension.as_str() {
            _ if bytes.starts_with(b"%PDF-") => {
                let found = pdf(bytes).ok_or_else(broken)?;
                if found.len() > MAX_PAGES {
                    return Err(bad(name, "il PDF ha più di 600 pagine.", "the PDF has more than 600 pages."));
                }
                let text: usize = found.iter().map(|s| s.text.trim().chars().count()).sum();
                if text < SCANNED * found.len() {
                    return Err(bad(
                        name,
                        "è una scansione senza testo. Serve un PDF con il testo selezionabile.",
                        "it is a scan without text. A PDF whose text can be selected is needed.",
                    ));
                }
                pages = u32::try_from(found.len()).ok();
                ("application/pdf", found)
            }
            "docx" => (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                word(bytes).ok_or_else(broken)?,
            ),
            "pptx" => {
                let found = slides(bytes).ok_or_else(broken)?;
                pages = u32::try_from(found.len()).ok();
                ("application/vnd.openxmlformats-officedocument.presentationml.presentation", found)
            }
            "xlsx" | "xlsm" | "xls" | "ods" => {
                ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", sheets(bytes).ok_or_else(broken)?)
            }
            "md" | "markdown" => ("text/markdown", markdown(&decode(bytes))),
            "html" | "htm" => ("text/html", html(&decode(bytes))),
            _ => {
                let wide = bytes.starts_with(&[0xff, 0xfe]) || bytes.starts_with(&[0xfe, 0xff]);
                if bytes.starts_with(b"PK\x03\x04") || (!wide && bytes[..bytes.len().min(4096)].contains(&0)) {
                    return Err(Error::UnsupportedFile(name.to_owned()));
                }
                let kind = match extension.as_str() {
                    "csv" => "text/csv",
                    "tsv" => "text/tab-separated-values",
                    "json" => "application/json",
                    "yaml" | "yml" => "application/yaml",
                    _ => "text/plain",
                };
                (kind, vec![Section { text: decode(bytes), ..Section::default() }])
            }
        };
        let (sections, truncated) = bounded(sections);
        if sections.is_empty() {
            return Err(bad(name, "non c'è testo leggibile.", "it has no readable text."));
        }
        let stem = name.rsplit_once('.').map_or(name, |(stem, _)| stem);
        Ok(Self {
            id: format!("doc.{}", slug(stem, "document")),
            name: name.to_owned(),
            media_type,
            sha256: Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect(),
            sections,
            pages,
            truncated,
        })
    }
}

fn pattern(text: &str) -> Regex {
    Regex::new(text).unwrap_or_else(|e| unreachable!("{e}"))
}

/// Text without control characters, trailing spaces and heaps of empty lines.
fn clean(text: &str) -> String {
    static CONTROL: LazyLock<Regex> = LazyLock::new(|| pattern(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u{ad}]"));
    static TRAILING: LazyLock<Regex> = LazyLock::new(|| pattern(r"[ \t]+\n"));
    static BLANK: LazyLock<Regex> = LazyLock::new(|| pattern(r"\n{3,}"));
    let text = text.replace("\r\n", "\n").replace('\r', "\n");
    let text = CONTROL.replace_all(&text, "");
    let text = TRAILING.replace_all(&text, "\n");
    BLANK.replace_all(&text, "\n\n").trim().to_owned()
}

fn bounded(sections: Vec<Section>) -> (Vec<Section>, bool) {
    let mut kept = Vec::new();
    let mut left = MAX_CHARS;
    for section in sections {
        let text = clean(&section.text);
        if text.is_empty() {
            continue;
        }
        let length = text.chars().count();
        if length > left {
            if left > 0 {
                kept.push(Section { text: text.chars().take(left).collect(), ..section });
            }
            return (kept, true);
        }
        left -= length;
        kept.push(Section { text, ..section });
    }
    (kept, false)
}

/// UTF-8, UTF-16 with a mark, or the Windows Latin encoding Excel still writes.
fn decode(bytes: &[u8]) -> String {
    let wide = |rest: &[u8], unit: fn([u8; 2]) -> u16| {
        let units: Vec<_> = rest.as_chunks::<2>().0.iter().map(|p| unit([p[0], p[1]])).collect();
        String::from_utf16_lossy(&units)
    };
    /// What Windows put where Latin 1 has nothing to print.
    const WINDOWS: [char; 32] = [
        '€', '\u{81}', '‚', 'ƒ', '„', '…', '†', '‡', 'ˆ', '‰', 'Š', '‹', 'Œ', '\u{8d}', 'Ž', '\u{8f}', '\u{90}', '‘',
        '’', '“', '”', '•', '–', '—', '˜', '™', 'š', '›', 'œ', '\u{9d}', 'ž', 'Ÿ',
    ];
    match bytes {
        [0xff, 0xfe, rest @ ..] => wide(rest, u16::from_le_bytes),
        [0xfe, 0xff, rest @ ..] => wide(rest, u16::from_be_bytes),
        [0xef, 0xbb, 0xbf, rest @ ..] => String::from_utf8_lossy(rest).into_owned(),
        _ => std::str::from_utf8(bytes).map_or_else(
            |_| {
                let letter =
                    |b: &u8| if (0x80..0xa0).contains(b) { WINDOWS[usize::from(b - 0x80)] } else { char::from(*b) };
                bytes.iter().map(letter).collect()
            },
            str::to_owned,
        ),
    }
}

fn pdf(bytes: &[u8]) -> Option<Vec<Section>> {
    let bytes = bytes.to_vec();
    // The reader can panic on malformed files.
    let pages = std::panic::catch_unwind(move || pdf_extract::extract_text_from_mem_by_pages(&bytes)).ok()?.ok()?;
    Some((1..).zip(pages).map(|(n, text)| Section { text, title: None, page: Some(n) }).collect())
}

type Archive<'a> = zip::ZipArchive<Cursor<&'a [u8]>>;

fn member(archive: &mut Archive<'_>, name: &str) -> Option<String> {
    let mut xml = String::new();
    archive.by_name(name).ok()?.take(MAX_XML).read_to_string(&mut xml).ok()?;
    Some(xml)
}

/// The characters behind `&amp;` and `&#233;`.
fn entity(reference: &quick_xml::events::BytesRef<'_>) -> Option<String> {
    if let Some(c) = reference.resolve_char_ref().ok()? {
        return Some(c.to_string());
    }
    Some(quick_xml::escape::resolve_predefined_entity(&reference.decode().ok()?).unwrap_or_default().to_owned())
}

/// Paragraphs under their headings, with the rows of tables as `cell | cell`.
fn word(bytes: &[u8]) -> Option<Vec<Section>> {
    let xml = member(&mut Archive::new(Cursor::new(bytes)).ok()?, "word/document.xml")?;
    let mut reader = quick_xml::Reader::from_str(&xml);
    let mut sections = Vec::new();
    let (mut title, mut lines): (Option<String>, Vec<String>) = (None, Vec::new());
    let (mut paragraph, mut heading, mut in_text, mut tables) = (String::new(), false, false, 0_u32);
    let (mut cell, mut row): (Vec<String>, Vec<String>) = (Vec::new(), Vec::new());
    loop {
        match reader.read_event().ok()? {
            Event::Start(e) => match e.local_name().into_inner() {
                b"t" => in_text = true,
                b"tbl" => tables += 1,
                _ => {}
            },
            Event::Empty(e) => match e.local_name().into_inner() {
                b"br" | b"cr" => paragraph.push('\n'),
                b"tab" => paragraph.push('\t'),
                b"pStyle" => {
                    let value = e.attributes().flatten().find(|a| a.key.local_name().into_inner() == b"val");
                    let style = value.map(|a| String::from_utf8_lossy(&a.value).to_lowercase()).unwrap_or_default();
                    heading =
                        ["heading", "title", "titolo", "titre", "berschrift"].iter().any(|s| style.starts_with(s));
                }
                _ => {}
            },
            Event::Text(t) if in_text => paragraph.push_str(&t.decode().ok()?),
            Event::GeneralRef(r) if in_text => paragraph.push_str(&entity(&r)?),
            Event::End(e) => match e.local_name().into_inner() {
                b"t" => in_text = false,
                b"p" => {
                    let text = std::mem::take(&mut paragraph).trim().to_owned();
                    let heads = std::mem::take(&mut heading);
                    if text.is_empty() {
                    } else if tables > 0 {
                        cell.push(text);
                    } else if heads {
                        if !lines.is_empty() {
                            sections.push(Section { text: lines.join("\n"), title: title.take(), page: None });
                        }
                        title = Some(text.clone());
                        lines = vec![text];
                    } else {
                        lines.push(text);
                    }
                }
                b"tc" => row.push(std::mem::take(&mut cell).join(" ")),
                b"tr" => {
                    let row = std::mem::take(&mut row);
                    if row.iter().any(|c| !c.is_empty()) {
                        lines.push(row.join(" | "));
                    }
                }
                b"tbl" => tables = tables.saturating_sub(1),
                _ => {}
            },
            Event::Eof => break,
            _ => {}
        }
    }
    if !lines.is_empty() {
        sections.push(Section { text: lines.join("\n"), title, page: None });
    }
    Some(sections)
}

fn slides(bytes: &[u8]) -> Option<Vec<Section>> {
    let mut archive = Archive::new(Cursor::new(bytes)).ok()?;
    let mut numbers: Vec<u32> = archive
        .file_names()
        .filter_map(|n| n.strip_prefix("ppt/slides/slide")?.strip_suffix(".xml")?.parse().ok())
        .collect();
    numbers.sort_unstable();
    let mut sections = Vec::new();
    for (page, number) in (1..).zip(numbers) {
        let xml = member(&mut archive, &format!("ppt/slides/slide{number}.xml"))?;
        let mut reader = quick_xml::Reader::from_str(&xml);
        let (mut lines, mut line, mut in_text) = (Vec::new(), String::new(), false);
        loop {
            match reader.read_event().ok()? {
                Event::Start(e) if e.local_name().into_inner() == b"t" => in_text = true,
                Event::Text(t) if in_text => line.push_str(&t.decode().ok()?),
                Event::GeneralRef(r) if in_text => line.push_str(&entity(&r)?),
                Event::End(e) => match e.local_name().into_inner() {
                    b"t" => in_text = false,
                    b"p" => lines.push(std::mem::take(&mut line).trim().to_owned()),
                    _ => {}
                },
                Event::Eof => break,
                _ => {}
            }
        }
        lines.retain(|l| !l.is_empty());
        sections.push(Section { text: lines.join("\n"), title: lines.first().cloned(), page: Some(page) });
    }
    Some(sections)
}

/// A cell as people see it: whole numbers without decimals, and days instead of the count Excel keeps.
fn cell(data: &Data) -> String {
    match data {
        Data::DateTime(at) if at.as_f64() >= 1.0 => {
            let seconds = (at.as_f64() * 86_400.0).round() as i64;
            let start = jiff::civil::date(1899, 12, 30).at(0, 0, 0, 0);
            match start.checked_add(jiff::SignedDuration::from_secs(seconds)) {
                Ok(at) if seconds % 86_400 == 0 => at.date().to_string(),
                Ok(at) => at.strftime("%Y-%m-%d %H:%M").to_string(),
                Err(_) => data.to_string(),
            }
        }
        Data::Empty | Data::Error(_) => String::new(),
        other => other.to_string().trim().to_owned(),
    }
}

fn sheets(bytes: &[u8]) -> Option<Vec<Section>> {
    let mut book = calamine::open_workbook_auto_from_rs(Cursor::new(bytes)).ok()?;
    let mut sections = Vec::new();
    for name in book.sheet_names().clone() {
        let Ok(range) = book.worksheet_range(&name) else { continue };
        let rows: Vec<String> = range
            .rows()
            .map(|row| row.iter().map(cell).collect::<Vec<_>>())
            .filter(|row| row.iter().any(|c| !c.is_empty()))
            .take(SHEET_ROWS)
            .map(|row| row.join(" | "))
            .collect();
        sections.push(Section { text: rows.join("\n"), title: Some(name), page: None });
    }
    Some(sections)
}

fn markdown(text: &str) -> Vec<Section> {
    static HEADING: LazyLock<Regex> = LazyLock::new(|| pattern(r"^#{1,6}\s+(.+?)\s*#*\s*$"));
    let mut sections = Vec::new();
    let (mut title, mut lines): (Option<String>, Vec<&str>) = (None, Vec::new());
    let mut fenced = false;
    let mut flush = |lines: &mut Vec<&str>, title: &mut Option<String>| {
        if lines.iter().any(|l| !l.trim().is_empty()) {
            sections.push(Section { text: lines.join("\n"), title: title.take(), page: None });
        }
        lines.clear();
    };
    for line in text.lines() {
        if line.trim_start().starts_with("```") || line.trim_start().starts_with("~~~") {
            fenced = !fenced;
        }
        match HEADING.captures(line).filter(|_| !fenced).and_then(|c| c.get(1)) {
            Some(heading) => {
                flush(&mut lines, &mut title);
                title = Some(heading.as_str().to_owned());
                lines.push(heading.as_str());
            }
            None => lines.push(line),
        }
    }
    flush(&mut lines, &mut title);
    sections
}

fn html(page: &str) -> Vec<Section> {
    const HIDDEN: [&str; 6] = ["script", "style", "noscript", "template", "svg", "head"];
    const BLOCK: [&str; 11] = ["p", "div", "br", "li", "tr", "section", "article", "table", "ul", "ol", "blockquote"];
    let mut sections = Vec::new();
    let (mut title, mut text, mut heading) = (None::<String>, String::new(), None::<String>);
    let mut rest = page;
    while let Some(start) = rest.find('<') {
        let words = unescape(&rest[..start]);
        heading.as_mut().unwrap_or(&mut text).push_str(&words);
        let tag = &rest[start..];
        let name: String = tag[1..]
            .trim_start_matches('/')
            .chars()
            .take_while(char::is_ascii_alphanumeric)
            .collect::<String>()
            .to_lowercase();
        let closes = tag.starts_with("</");
        let end = if tag.starts_with("<!--") {
            tag.find("-->").map(|e| e + 3)
        } else if !closes && HIDDEN.contains(&name.as_str()) {
            let lower = tag.to_ascii_lowercase();
            lower.find(&format!("</{name}")).and_then(|e| Some(e + tag.get(e..)?.find('>')? + 1))
        } else {
            tag.find('>').map(|e| e + 1)
        };
        if matches!(name.as_str(), "h1" | "h2" | "h3" | "h4") {
            if closes {
                if let Some(found) = heading.take() {
                    let found = found.split_whitespace().collect::<Vec<_>>().join(" ");
                    text = format!("{found}\n");
                    title = Some(found).filter(|t| !t.is_empty());
                }
            } else {
                if !text.trim().is_empty() {
                    sections.push(Section { text: std::mem::take(&mut text), title: title.take(), page: None });
                }
                text.clear();
                heading = Some(String::new());
            }
        } else if BLOCK.contains(&name.as_str()) {
            text.push('\n');
        } else if !closes && matches!(name.as_str(), "td" | "th") {
            text.push_str(" | ");
        }
        match end.and_then(|e| tag.get(e..)) {
            Some(after) => rest = after,
            None => {
                rest = "";
                break;
            }
        }
    }
    text.push_str(&unescape(rest));
    if !text.trim().is_empty() {
        sections.push(Section { text, title, page: None });
    }
    static SPACES: LazyLock<Regex> = LazyLock::new(|| pattern(r"[ \t]{2,}"));
    for section in &mut sections {
        section.text = SPACES.replace_all(&section.text, " ").into_owned();
    }
    sections
}

fn unescape(text: &str) -> String {
    static REFERENCE: LazyLock<Regex> = LazyLock::new(|| pattern(r"&(#x?[0-9a-fA-F]+|[a-zA-Z]+);"));
    REFERENCE
        .replace_all(text, |found: &regex::Captures<'_>| {
            let name = &found[1];
            let number = name.strip_prefix("#x").or(name.strip_prefix("#X")).map(|n| u32::from_str_radix(n, 16));
            if let Some(code) = number.or_else(|| name.strip_prefix('#').map(str::parse)) {
                return code.ok().and_then(char::from_u32).unwrap_or(' ').to_string();
            }
            let letter = match name {
                "amp" => "&",
                "lt" => "<",
                "gt" => ">",
                "quot" => "\"",
                "apos" => "'",
                "nbsp" => " ",
                "euro" => "€",
                "agrave" => "à",
                "egrave" => "è",
                "eacute" => "é",
                "igrave" => "ì",
                "ograve" => "ò",
                "ugrave" => "ù",
                "ndash" => "–",
                "mdash" => "—",
                "hellip" => "…",
                _ => return found[0].to_owned(),
            };
            letter.to_owned()
        })
        .into_owned()
}

/// Several sections in a row, as much as one request takes.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct Chunk {
    pub text: String,
    pub from: Option<u32>,
    pub to: Option<u32>,
    pub title: Option<String>,
}

const CHUNK: usize = 6000;
/// The end of one piece opens the next, so that a definition across the two is seen whole.
const OVERLAP: usize = 400;

pub(crate) fn chunks(document: &Document) -> Vec<Chunk> {
    let mut found = Vec::new();
    let mut parts: Vec<(&Section, String)> = Vec::new();
    let (mut size, mut carry) = (0, String::new());
    let mut emit = |parts: &mut Vec<(&Section, String)>, carry: &mut String| {
        let body = parts.iter().map(|(_, p)| p.as_str()).collect::<Vec<_>>().join("\n\n");
        let (Some((first, _)), Some((last, _))) = (parts.first(), parts.last()) else { return };
        found.push(Chunk {
            text: if carry.is_empty() { body.clone() } else { format!("{carry}\n\n{body}") },
            from: first.page,
            to: last.page,
            title: first.title.clone(),
        });
        let length = body.chars().count();
        *carry = if length > OVERLAP { body.chars().skip(length - OVERLAP).collect() } else { String::new() };
        parts.clear();
    };
    for section in &document.sections {
        for piece in pieces(&section.text, CHUNK) {
            let length = piece.chars().count() + 2;
            if !parts.is_empty() && size + length > CHUNK {
                emit(&mut parts, &mut carry);
                size = 0;
            }
            size += length;
            parts.push((section, piece));
        }
    }
    emit(&mut parts, &mut carry);
    found
}

/// Splits after what `ends` a sentence, where a space follows.
pub(crate) fn sentences<'a>(text: &'a str, ends: &[char]) -> Vec<&'a str> {
    let mut found = Vec::new();
    let (mut start, mut ended) = (0, false);
    let mut letters = text.char_indices().peekable();
    while let Some((at, c)) = letters.next() {
        if ended && c.is_whitespace() {
            let mut next = at + c.len_utf8();
            while let Some((n, space)) = letters.next_if(|(_, c)| c.is_whitespace()) {
                next = n + space.len_utf8();
            }
            found.push(&text[start..at]);
            start = next;
        }
        ended = ends.contains(&c);
    }
    found.push(&text[start..]);
    found
}

/// Breaks at paragraphs, then at sentences, then wherever it must.
fn pieces(text: &str, limit: usize) -> Vec<String> {
    static PARAGRAPH: LazyLock<Regex> = LazyLock::new(|| pattern(r"\n\s*\n"));
    let length = |t: &str| t.chars().count();
    if length(text) <= limit {
        return vec![text.to_owned()];
    }
    let mut found = Vec::new();
    for paragraph in PARAGRAPH.split(text) {
        if length(paragraph) <= limit {
            found.push(paragraph.to_owned());
            continue;
        }
        let mut current = String::new();
        for sentence in sentences(paragraph, &['.', '!', '?', ';', ':']) {
            let letters: Vec<char> = sentence.chars().collect();
            let whole = (letters.len().saturating_sub(1)) / limit;
            for part in letters.chunks(limit).take(whole) {
                found.push(part.iter().collect());
            }
            let sentence: String = letters[whole * limit..].iter().collect();
            if !current.is_empty() && length(&current) + 1 + length(&sentence) > limit {
                found.push(std::mem::replace(&mut current, sentence));
            } else {
                current = format!("{current} {sentence}").trim().to_owned();
            }
        }
        if !current.is_empty() {
            found.push(current);
        }
    }
    found.retain(|p| !p.trim().is_empty());
    found
}

/// A short piece of a document that search can give back as it is.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Passage {
    pub id: String,
    pub source: String,
    pub text: String,
    pub section: Option<String>,
    pub page: Option<u32>,
}

const PASSAGE: usize = 700;

pub fn passages(documents: &[Document]) -> Vec<Passage> {
    let mut found = Vec::new();
    for document in documents {
        let texts = document.sections.iter().flat_map(|s| short_pieces(&s.text).into_iter().map(move |t| (s, t)));
        for (n, (section, text)) in texts.enumerate() {
            found.push(Passage {
                id: format!("{}#{n}", document.id),
                source: document.id.clone(),
                text,
                section: section.title.clone(),
                page: section.page,
            });
        }
    }
    found
}

/// Paragraphs, put together while they fit and split at lines or sentences when they do not.
fn short_pieces(text: &str) -> Vec<String> {
    static BLANK: LazyLock<Regex> = LazyLock::new(|| pattern(r"\n\s*\n"));
    let length = |t: &str| t.chars().count();
    let mut found = Vec::new();
    let mut current = String::new();
    for paragraph in BLANK.split(text).map(str::trim).filter(|p| !p.is_empty()) {
        let mut parts = vec![paragraph.to_owned()];
        if length(paragraph) > PASSAGE {
            let lines = paragraph.contains('\n');
            let units = if lines { paragraph.split('\n').collect() } else { sentences(paragraph, &['.', '!', '?']) };
            parts.clear();
            for unit in units {
                match parts.last_mut() {
                    Some(last) if length(last) + length(unit) < PASSAGE => {
                        last.push(if lines { '\n' } else { ' ' });
                        last.push_str(unit);
                    }
                    _ => parts.extend(unit.chars().collect::<Vec<_>>().chunks(PASSAGE).map(|p| p.iter().collect())),
                }
            }
        }
        for part in parts {
            if !current.is_empty() && length(&current) + length(&part) + 2 > PASSAGE {
                found.push(std::mem::take(&mut current));
            }
            if !current.is_empty() {
                current.push_str("\n\n");
            }
            current.push_str(&part);
        }
    }
    if !current.is_empty() {
        found.push(current);
    }
    found
}

#[cfg(test)]
mod tests {
    #![allow(clippy::unwrap_used)]
    use std::io::Write as _;

    use super::*;

    fn zipped(files: &[(&str, &str)]) -> Vec<u8> {
        let mut zip = zip::ZipWriter::new(Cursor::new(Vec::new()));
        for (name, text) in files {
            zip.start_file(*name, zip::write::SimpleFileOptions::default()).unwrap();
            zip.write_all(text.as_bytes()).unwrap();
        }
        zip.finish().unwrap().into_inner()
    }

    #[test]
    fn word_keeps_headings_and_tables() {
        let p = |style: &str, text: &str| {
            format!("<w:p><w:pPr><w:pStyle w:val=\"{style}\"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>")
        };
        let xml = format!(
            "<w:document xmlns:w=\"w\"><w:body>{}{}{}<w:tbl><w:tr><w:tc>{}</w:tc><w:tc>{}</w:tc></w:tr></w:tbl></w:body></w:document>",
            p("Titolo1", "Regole"),
            p("Normal", "Ricerca &amp; sviluppo"),
            p("Heading2", "Livelli"),
            p("Normal", "Gold"),
            p("Normal", "4 ore")
        );
        let found = Document::read("Policy interna.docx", &zipped(&[("word/document.xml", &xml)])).unwrap();
        assert_eq!(found.id, "doc.policy_interna");
        let titles: Vec<_> = found.sections.iter().map(|s| s.title.as_deref().unwrap()).collect();
        assert_eq!(titles, ["Regole", "Livelli"]);
        assert_eq!(found.sections[0].text, "Regole\nRicerca & sviluppo");
        assert_eq!(found.sections[1].text, "Livelli\nGold | 4 ore");
    }

    #[test]
    fn slides_come_in_the_order_people_see() {
        let slide =
            |t: &str| format!("<p:sld xmlns:a=\"a\" xmlns:p=\"p\"><a:p><a:r><a:t>{t}</a:t></a:r></a:p></p:sld>");
        let (a, b, c) = (slide("uno"), slide("due"), slide("dieci"));
        let bytes =
            zipped(&[("ppt/slides/slide10.xml", &c), ("ppt/slides/slide2.xml", &b), ("ppt/slides/slide1.xml", &a)]);
        let found = Document::read("a.pptx", &bytes).unwrap();
        let text: Vec<_> = found.sections.iter().map(|s| (s.page.unwrap(), s.text.as_str())).collect();
        assert_eq!(text, [(1, "uno"), (2, "due"), (3, "dieci")]);
    }

    #[test]
    fn markdown_and_pages_are_cut_at_their_headings() {
        let found =
            Document::read("a.md", b"intro\n\n# One\ntext\n```\n# not a heading\n```\n## Two ##\nmore").unwrap();
        let titles: Vec<_> = found.sections.iter().map(|s| s.title.as_deref()).collect();
        assert_eq!(titles, [None, Some("One"), Some("Two")]);
        let page = b"<head><title>x</title></head><h1>Rules</h1><style>p{}</style><p>Fish &amp; chips<br>daily</p><h2>Who</h2><p>Citt&agrave;</p>";
        let found = Document::read("a.html", page).unwrap();
        assert_eq!(found.sections[0].text, "Rules\n\nFish & chips\ndaily");
        assert_eq!(
            (found.sections[1].title.as_deref(), found.sections[1].text.as_str()),
            (Some("Who"), "Who\n\nCittà")
        );
    }

    #[test]
    fn a_broken_file_is_an_error_and_not_a_crash() {
        for (name, bytes) in [
            ("a.pdf", &b"%PDF-1.4 rubbish"[..]),
            ("a.docx", b"PK\x03\x04no"),
            ("a.xlsx", b"no"),
            ("a.bin", b"a\0b"),
            ("a.txt", b""),
        ] {
            assert!(Document::read(name, bytes).is_err(), "{name}");
        }
        assert_eq!(decode(b"perch\xe9 \x80 5"), "perché € 5");
    }

    #[test]
    fn long_texts_are_cut_where_people_would_cut_them() {
        assert_eq!(sentences("One. Two!  Three", &['.', '!']), ["One.", "Two!", "Three"]);
        let text = format!("{}.\n\n{}", "a b ".repeat(1400), "c. ".repeat(900));
        let document = Document {
            id: "doc.a".into(),
            name: "a".into(),
            media_type: "text/plain",
            sha256: String::new(),
            sections: vec![Section { text, title: None, page: Some(1) }],
            pages: None,
            truncated: false,
        };
        let found = chunks(&document);
        assert!(found.len() == 2 && found.iter().all(|c| c.text.chars().count() <= CHUNK + OVERLAP + 2));
        assert!(passages(&[document]).iter().all(|p| p.text.chars().count() <= PASSAGE));
    }
}
