//! Slider and amount rules of the sharing controls (desktop-client "Sharing slider bounds", "Answer asks",
//! "Slider maximums round down", "Not enough room to give", "Ask someone for tokens", "Dollar plan asks").

pub const STEP: u32 = 5;
pub const LIMIT_FLOOR: u32 = 10;
pub const NO_ROOM: &str = "Not enough room left to give";
pub const DOLLAR_LABEL: &str = "every week";
/// (`AskCreate.duration`, label) for "For how long?".
pub const DURATIONS: [(&str, &str); 3] = [
    ("1d", "1 day"),
    ("1w", "1 week"),
    ("until_stopped", "Until stopped"),
];

const EPS: f64 = 1e-9;

fn floor5(v: f64) -> u32 {
    ((v + EPS) / STEP as f64).floor().max(0.0) as u32 * STEP
}

fn ceil5(v: f64) -> u32 {
    ((v - EPS) / STEP as f64).ceil().max(0.0) as u32 * STEP
}

/// "Don't let others go over" minimum: larger of 10% and the active gifts rounded up to 5%.
pub fn limit_min(gift_sum: f64) -> u32 {
    ceil5(gift_sum).max(LIMIT_FLOOR)
}

#[derive(Debug, PartialEq, Eq)]
pub struct RuleError;

/// Maximum: the group's highest limit, or the provider's when set lower. A provider value under 10% is refused.
pub fn limit_max(group_highest: u32, provider_highest: Option<u32>) -> Result<u32, RuleError> {
    match provider_highest {
        Some(p) if p < LIMIT_FLOOR => Err(RuleError),
        Some(p) => Ok(p.min(group_highest)),
        None => Ok(group_highest),
    }
}

/// Nearest multiple of 5.
pub fn snap(v: u32) -> u32 {
    (v + STEP / 2) / STEP * STEP
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BarStyle {
    Normal,
    Warn,
    Danger,
}

/// Bar of the user's use of a gift: warning from 75% used, danger from 90%.
pub fn gift_bar(used: f64, gift: f64) -> BarStyle {
    if used * 100.0 >= 90.0 * gift - EPS {
        BarStyle::Danger
    } else if used * 100.0 >= 75.0 * gift - EPS {
        BarStyle::Warn
    } else {
        BarStyle::Normal
    }
}

fn steps(max: u32) -> Vec<u32> {
    (1..=max / STEP).map(|i| i * STEP).collect()
}

/// "How much every <window>?": 5% to the biggest gift in 5% steps.
pub fn ask_options(biggest_gift: u32) -> Vec<u32> {
    steps(floor5(biggest_gift as f64))
}

/// Dollar plans: $5 up to the biggest gift percent of the weekly budget, $5 steps.
pub fn dollar_options(weekly_budget: u32, biggest_gift_pct: u32) -> Vec<u32> {
    steps(floor5(
        weekly_budget as f64 * biggest_gift_pct as f64 / 100.0,
    ))
}

/// A slider maximum rounded down to the step; `None` when below 5 (no gift possible, Yes disabled).
pub fn round_max(max: f64) -> Option<u32> {
    Some(floor5(max)).filter(|m| *m >= STEP)
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Range {
    pub min: u32,
    pub max: u32,
}

/// "Give <name>": 5 to the smaller of the biggest gift and the room under the limit; `None` = not enough room.
pub fn give_range(limit: f64, given: f64, biggest: f64) -> Option<Range> {
    round_max(biggest.min(limit - given)).map(|max| Range { min: STEP, max })
}
