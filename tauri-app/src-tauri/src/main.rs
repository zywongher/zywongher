// 入口：调用 lib.rs 的 run()
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    vision_station::run();
}
