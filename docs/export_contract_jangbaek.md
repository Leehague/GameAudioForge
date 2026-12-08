{
  "schema_version": "jangbaek_audio_v1",
  "buses": {
    "master": 1.0,
    "bgm": 0.70,
    "sfx": 0.85,
    "ambience": 0.55,
    "ui": 0.80,
    "bgm_crossfade_sec": 1.2
  },
  "bgm": [
    {
      "id": "bgm_title",
      "name": "장백비록 메인 테마",
      "path": "assets/audio/bgm/bgm_title.ogg",
      "volume": 0.85,
      "loop": true,
      "loop_start_sec": 6.40,
      "loop_end_sec": 92.80,
      "fade_in_sec": 1.5,
      "fade_out_sec": 1.0,
      "bpm": 86,
      "layers": [],
      "meta": {
        "source": "ai_acestep",
        "license": "Apache-2.0",
        "lufs": -16.0
      }
    },
    {
      "id": "bgm_unheung_town",
      "name": "운흥촌 산중 마을",
      "path": "assets/audio/bgm/bgm_unheung_town.ogg",
      "volume": 0.75,
      "loop": true,
      "loop_start_sec": 4.00,
      "loop_end_sec": 76.00,
      "fade_in_sec": 1.2,
      "fade_out_sec": 1.2,
      "bpm": 90,
      "layers": [],
      "meta": {
        "source": "import",
        "license": "commercial_owned",
        "lufs": -16.0
      }
    },
    {
      "id": "bgm_boss_dokkaebi",
      "name": "대도깨비 왕 쇠뿔 결전",
      "path": "assets/audio/bgm/bgm_boss_dokkaebi.ogg",
      "volume": 0.90,
      "loop": true,
      "loop_start_sec": 2.50,
      "loop_end_sec": 64.00,
      "fade_in_sec": 0.5,
      "fade_out_sec": 1.0,
      "bpm": 138,
      "layers": [],
      "meta": {
        "source": "ai_acestep",
        "license": "Apache-2.0",
        "lufs": -14.0
      }
    }
  ],
  "sfx": [
    {
      "id": "sfx_sword_slash",
      "name": "기본 검격",
      "bus": "sfx",
      "variants": [
        "assets/audio/sfx/sfx_sword_slash_01.wav",
        "assets/audio/sfx/sfx_sword_slash_02.wav"
      ],
      "volume": 0.85,
      "pitch_min": 0.92,
      "pitch_max": 1.08,
      "cooldown_sec": 0.06,
      "max_voices": 4,
      "meta": {
        "source": "cc0_processed",
        "license": "CC0-1.0",
        "lufs": -14.0
      }
    },
    {
      "id": "sfx_dosul_cast",
      "name": "도술 결계 시전",
      "bus": "sfx",
      "variants": [
        "assets/audio/sfx/sfx_dosul_cast.wav"
      ],
      "volume": 0.90,
      "pitch_min": 0.96,
      "pitch_max": 1.04,
      "cooldown_sec": 0.12,
      "max_voices": 3,
      "meta": {
        "source": "ai_stable_audio",
        "license": "Stability-Community",
        "lufs": -14.0
      }
    },
    {
      "id": "sfx_ui_click",
      "name": "UI 버튼 클릭",
      "bus": "ui",
      "variants": [
        "assets/audio/sfx/sfx_ui_click.wav"
      ],
      "volume": 0.70,
      "pitch_min": 0.98,
      "pitch_max": 1.02,
      "cooldown_sec": 0.04,
      "max_voices": 2,
      "meta": {
        "source": "cc0_processed",
        "license": "CC0-1.0",
        "lufs": -18.0
      }
    }
  ],
  "bindings": {
    "states": {
      "title": "bgm_title",
      "victory": "bgm_title",
      "gameover": "bgm_title",
      "mindscape": "bgm_boss_dokkaebi"
    },
    "maps": {
      "map_hanyang": "bgm_unheung_town",
      "town": "bgm_unheung_town",
      "boss_room": "bgm_boss_dokkaebi"
    },
    "regions": {
      "town_village": "bgm_unheung_town",
      "town_backhill": "bgm_field_jangbaek",
      "ow_taebaek_forest": "bgm_field_jangbaek"
    },
    "skills": {
      "default_martial": "sfx_sword_slash",
      "default_dosul": "sfx_dosul_cast",
      "default_gyeonggong": "sfx_roll",
      "whirlwind_slash": "sfx_sword_slash"
    },
    "events": {
      "player_attack": "sfx_sword_slash",
      "player_hit": "sfx_hit_flesh",
      "player_roll": "sfx_roll",
      "monster_hit": "sfx_hit_flesh",
      "monster_die": "sfx_monster_die",
      "boss_enrage": "sfx_boss_roar",
      "ui_click": "sfx_ui_click",
      "ui_open": "sfx_ui_click",
      "quest_accept": "sfx_ui_click",
      "quest_complete": "sfx_quest_complete",
      "level_up": "sfx_level_up",
      "gold_gain": "sfx_coin"
    }
  }
}