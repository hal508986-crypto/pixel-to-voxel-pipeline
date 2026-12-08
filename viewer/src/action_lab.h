#pragma once

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"
#include "voxel_instancing.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <random>
#include <string>
#include <vector>

namespace action_lab
{

enum ActionState
{
    ACT_FREE = 0,
    ACT_COMBO1 = 1,   // Quick lunging slash (small hitstop)
    ACT_COMBO2 = 2,   // Reverse step double-slash (medium hitstop + mini-lift)
    ACT_COMBO3 = 3,   // Heavy windup -> wide finisher wave (heavy hitstop + finish slow-mo!)
    ACT_IAI_DASH = 4, // Quiet windup -> ultra-fast afterimage dash-through -> delayed cross detonation!
    ACT_SPEAR_WAVE = 5, // Ground-erupting 3x3 / 5x5 spear wave -> chain juggle launch!
    ACT_MYSTIC_ARTE = 6, // Tales-style cinematic letterbox + camera orbit + 3x blitz + 5x5 climax + slow-mo!
    ACT_DODGE = 7
};

struct FeelToggles
{
    bool hitstop = true;       // F1: Impact freeze-frames
    bool cameraFx = true;      // F2: Shake, dynamic zoom, Mystic Arte orbit & letterbox
    bool slowMoTiming = true;  // F3: Anticipation pause & finisher slow-motion ("Ma")
    bool afterimageFlash = true; // F4: Ghost afterimages & white hit-flash + hit jitter
};

enum EnemyKind
{
    ENEMY_SLIME = 0,    // Slime v2: Idle, Hop, Tackle, SlimeSpit
    ENEMY_SKELETON = 1, // Skeleton Spearman: Idle, Walk, SpearThrust, SpearSweep, Guard
    ENEMY_ZOMBIE = 2,   // Zombie: Idle, Walk, ClawSwipe, FrenzyClaw
    ENEMY_GOLEM = 3,    // Ancient Stone Golem: Idle, Walk, HeavyPunch, DoubleSlam
    ENEMY_WYVERN = 4,   // Airborne Wyvern: Idle, Fly, TailWhip, FireballSpit
    ENEMY_KIND_COUNT = 5
};

struct ActionEnemy
{
    int id = 0;
    int kind = ENEMY_SKELETON;
    bool alive = true;
    Vector3 pos{};
    Vector3 vel{};
    float yawDeg = 0.0f;
    float hp = 1000.0f;
    float maxHp = 1000.0f;
    float flashTimer = 0.0f;     // White impact flash duration
    float hitShakeTimer = 0.0f;  // High-frequency horizontal vibration during hitstop
    float stunTimer = 0.0f;
    float attackTimer = 0.0f;    // Active enemy attack animation duration
    float attackCooldown = 2.0f; // Periodic showcase of each monster's custom attack!
    bool attackVfxFired = false;
    float respawnTimer = 0.0f;
    float animT = 0.0f;
    int clip = 0;
    bool markedForDelayed = false; // Marked by Iai Dash for delayed explosion!
    float delayedTimer = 0.0f;
    int hitToken = -1; // Prevents same swing hitting the same enemy twice
};

struct AfterimageGhost
{
    bool alive = false;
    int heroType = 0; // 0=Ibuki, 1=Hilde
    Vector3 pos{};
    float yawDeg = 0.0f;
    int clip = 2;
    int frame = 0;
    float age = 0.0f;
    float life = 0.36f;
    Color tint{};
};

struct HitSparkVox
{
    bool alive = false;
    Vector3 pos{};
    Vector3 vel{};
    Vector3 rot{};
    Vector3 avel{};
    Vector3 scale{ 0.08f, 0.08f, 0.08f };
    Color color{};
    float age = 0.0f;
    float life = 0.35f;
    float gravity = 9.0f;
    float drag = 2.6f;
    uint8_t mode = 0; // 0=spark/debris, 1=slash cross ribbon, 2=delayed mark ring
};

struct DamagePopup
{
    Vector3 worldPos{};
    int amount = 0;
    bool critical = false;
    bool mystic = false;
    const char* tag = nullptr; // e.g. "BREAK!", "LAUNCH!", "DETONATE!"
    float age = 0.0f;
    float life = 0.95f;
    float vx = 0.0f;
};

struct ActionPlayer
{
    int heroIdx = 0; // 0=Ibuki, 1=Hilde
    Vector3 pos{ 0.0f, 0.0f, 3.5f };
    float yawDeg = 180.0f;
    ActionState state = ACT_FREE;
    float stateTime = 0.0f;
    float stateDur = 0.0f;
    int swingToken = 1;
    bool impactFired = false;
    int mysticPhase = 0;
    int mysticTargetIdx = -1;
    Vector3 dashStart{};
    Vector3 dashEnd{};
    bool comboQueued = false;
    float comboWindowTimer = 0.0f;
    int nextComboStep = 1;
    float ghostAcc = 0.0f;
    int clip = 0;
    float clipFrac = -1.0f; // >=0 locks exact animation fraction for crisp "Ma" posing!
    float moveAnimT = 0.0f;
};

class ActionSparkRenderer
{
public:
    void Init()
    {
        if (ready_) return;
        cubeMesh_ = GenMeshCube(1.0f, 1.0f, 1.0f);
        cubeMat_ = LoadMaterialDefault();
        buf_.Reserve(2048);
        ready_ = true;
    }

    void Unload()
    {
        if (!ready_) return;
        buf_.Unload();
        UnloadMesh(cubeMesh_);
        cubeMat_.shader.id = rlGetShaderIdDefault();
        UnloadMaterial(cubeMat_);
        ready_ = false;
    }

    void Draw(const std::vector<HitSparkVox>& sparks, Shader& instStaticShader, int enableLitLoc, bool restoreLit)
    {
        if (!ready_) return;
        // Group into 4 crisp palette buckets so all combat sparks/slashes render in <= 4 instanced draw calls!
        // 0: White-Gold Flash, 1: Crimson/Azure Primary, 2: Deep Accent, 3: Dark Debris
        std::vector<float16> buckets[4];
        static const Color kCols[4] = {
            { 255, 250, 224, 255 },
            { 255,  78, 112, 255 },
            {  92, 224, 255, 255 },
            {  36,  28,  42, 255 }
        };

        for (const auto& s : sparks)
        {
            if (!s.alive) continue;
            float t = s.age / std::max(0.001f, s.life);
            float sx = 1.0f, sy = 1.0f, sz = 1.0f;
            if (s.mode == 1)
            {
                // Sharp anime cross-slash flash: snaps wide instantly, thins out rapidly
                float f = std::max(0.0f, 1.0f - t);
                sx = 1.0f + 0.65f * t;
                sy = f * f;
                sz = f * f;
            }
            else if (s.mode == 2)
            {
                // Delayed detonation target seal pulsing on marked enemy
                float pulse = 0.85f + 0.25f * std::sin(s.age * 38.0f);
                sx = sz = pulse;
                sy = 1.0f;
            }
            else
            {
                float f = std::max(0.0f, 1.0f - t);
                sx = sy = sz = f;
            }
            if (sx < 0.03f && sy < 0.03f) continue;

            Matrix m = MatrixMultiply(
                MatrixMultiply(MatrixScale(s.scale.x * sx, s.scale.y * sy, s.scale.z * sz), MatrixRotateXYZ(s.rot)),
                MatrixTranslate(s.pos.x, s.pos.y, s.pos.z));

            int bIdx = 0;
            if (s.color.r > 235 && s.color.g > 220) bIdx = 0;
            else if (s.color.r > s.color.b + 40) bIdx = 1;
            else if (s.color.b > s.color.r + 30) bIdx = 2;
            else bIdx = 3;
            buckets[bIdx].push_back(MatrixToFloatV(m));
        }

        int off = 0;
        SetShaderValue(instStaticShader, enableLitLoc, &off, SHADER_UNIFORM_INT);
        InstancedDrawPass pass;
        pass.Begin(instStaticShader);
        for (int i = 0; i < 4; ++i)
        {
            if (buckets[i].empty()) continue;
            buf_.UploadFloat16(buckets[i], true);
            cubeMat_.maps[MATERIAL_MAP_DIFFUSE].color = kCols[i];
            pass.DrawMeshPersistent(cubeMesh_, cubeMat_, buf_);
        }
        pass.End();
        int litRestore = restoreLit ? 1 : 0;
        SetShaderValue(instStaticShader, enableLitLoc, &litRestore, SHADER_UNIFORM_INT);
    }

private:
    bool ready_ = false;
    Mesh cubeMesh_{};
    Material cubeMat_{};
    PersistentInstanceBuffer buf_;
};

class ActionCombatLab
{
public:
    FeelToggles feel{};
    ActionPlayer player{};
    std::vector<ActionEnemy> enemies;
    std::vector<AfterimageGhost> ghosts;
    std::vector<HitSparkVox> sparks;
    std::vector<DamagePopup> popups;

    // Juice / "Ma" / Camera Directors
    float hitstopTimer = 0.0f;      // Hard impact freeze-frame (real seconds)
    float timeScale = 1.0f;         // Current simulation timescale
    float slowMoTimer = 0.0f;       // Timed slow-motion window
    float slowMoTarget = 1.0f;
    float shakeAmp = 0.0f;          // Screen shake intensity (meters)
    float shakeTime = 0.0f;
    float screenFlashAlpha = 0.0f;  // Subtle crisp white/crimson impact flash
    Color screenFlashCol = RAYWHITE;
    float letterboxAmt = 0.0f;      // 0..1 cinematic black bars for Mystic Arte
    float darkBackdropAmt = 0.0f;   // 0..1 dramatic arena dim during Mystic Arte
    bool cutinActive = false;       // Official 2D anime cut-in overlay phase!
    float cutinProgress = 0.0f;     // 0..1 normalized progress through cut-in (0.00..1.05s)
    float camZoomBias = 0.0f;       // Negative = zoom in dramatically on impacts / Mystic Arte
    float camYawOffset = 0.0f;      // Dynamic camera sweep during Mystic Arte
    float camPitchOffset = 0.0f;
    Vector3 camFocusOverride{};
    float camFocusBlend = 0.0f;

    // Tales-style Combo HUD & Arte Banner
    int comboHits = 0;
    int comboDamage = 0;
    float comboDecayTimer = 0.0f;
    float comboPopScale = 1.0f;
    std::string arteBannerTitle;
    std::string arteBannerSub;
    float arteBannerTimer = 0.0f;
    Color arteBannerCol{ 255, 72, 108, 255 };

    // Callback to trigger SceneVfxController in main.cpp
    std::function<void(int vfxKind, Vector3 origin, float yawDeg)> onTriggerVfx;

    void Init(uint32_t seed = 20261207u)
    {
        rng_.seed(seed);
        ghosts.resize(28);
        sparks.resize(1536);
        ResetArena();
    }

    void ResetArena()
    {
        player = ActionPlayer{};
        player.pos = { 0.0f, 0.0f, 4.2f };
        player.yawDeg = 180.0f;
        hitstopTimer = 0.0f;
        slowMoTimer = 0.0f;
        timeScale = 1.0f;
        shakeAmp = 0.0f;
        letterboxAmt = 0.0f;
        darkBackdropAmt = 0.0f;
        cutinActive = false;
        cutinProgress = 0.0f;
        camZoomBias = 0.0f;
        camYawOffset = 0.0f;
        camPitchOffset = 0.0f;
        camFocusBlend = 0.0f;
        comboHits = 0;
        comboDamage = 0;
        comboDecayTimer = 0.0f;
        arteBannerTimer = 0.0f;
        for (auto& g : ghosts) g.alive = false;
        for (auto& s : sparks) s.alive = false;
        popups.clear();

        // Spawn the full 5-species Claude-built enemy roster (8 units total):
        // 2x Slime v2, 2x Skeleton Spearman, 2x Zombie, 1x Ancient Stone Golem (Boss), 1x Airborne Wyvern!
        enemies.clear();
        struct SpawnPt { float x, z; int kind; };
        static const SpawnPt kSpawns[8] = {
            { -1.6f,  0.5f, ENEMY_SKELETON },
            {  1.6f,  0.5f, ENEMY_SKELETON },
            { -2.8f,  1.6f, ENEMY_SLIME    },
            {  2.8f,  1.6f, ENEMY_SLIME    },
            { -1.4f, -1.3f, ENEMY_ZOMBIE   },
            {  1.4f, -1.3f, ENEMY_ZOMBIE   },
            { -0.2f, -3.1f, ENEMY_GOLEM    },
            {  2.6f, -2.8f, ENEMY_WYVERN   },
        };
        for (int i = 0; i < 8; ++i)
        {
            ActionEnemy e{};
            e.id = i;
            e.kind = kSpawns[i].kind;
            e.pos = { kSpawns[i].x, 0.0f, kSpawns[i].z };
            e.yawDeg = std::atan2(player.pos.x - e.pos.x, player.pos.z - e.pos.z) * RAD2DEG;
            if (e.kind == ENEMY_GOLEM) e.maxHp = 3200.0f;
            else if (e.kind == ENEMY_WYVERN) e.maxHp = 2400.0f;
            else if (e.kind == ENEMY_SLIME) e.maxHp = 950.0f;
            else e.maxHp = 1600.0f;
            e.hp = e.maxHp;
            e.animT = i * 0.37f;
            e.attackCooldown = 1.4f + (i % 4) * 0.65f;
            enemies.push_back(e);
        }
    }

    int FindNearestEnemy(Vector3 from, float maxDist = 14.0f) const
    {
        int best = -1;
        float bestD = maxDist;
        for (int i = 0; i < static_cast<int>(enemies.size()); ++i)
        {
            if (!enemies[i].alive) continue;
            float d = std::hypot(enemies[i].pos.x - from.x, enemies[i].pos.z - from.z);
            if (d < bestD) { bestD = d; best = i; }
        }
        return best;
    }

    void FaceNearestOrKeep(float maxDist = 10.0f)
    {
        int idx = FindNearestEnemy(player.pos, maxDist);
        if (idx >= 0)
        {
            float dx = enemies[idx].pos.x - player.pos.x;
            float dz = enemies[idx].pos.z - player.pos.z;
            if (std::hypot(dx, dz) > 0.1f)
            {
                player.yawDeg = std::atan2(dx, dz) * RAD2DEG;
            }
        }
    }

    void RequestComboAttack()
    {
        if (player.state == ACT_MYSTIC_ARTE) return;
        if (player.state == ACT_FREE || player.state == ACT_DODGE)
        {
            StartComboStep(player.comboWindowTimer > 0.0f ? player.nextComboStep : 1);
        }
        else if (player.state == ACT_COMBO1 || player.state == ACT_COMBO2)
        {
            player.comboQueued = true;
        }
    }

    void StartComboStep(int step)
    {
        FaceNearestOrKeep(9.0f);
        player.state = (step == 1) ? ACT_COMBO1 : ((step == 2) ? ACT_COMBO2 : ACT_COMBO3);
        player.stateTime = 0.0f;
        player.stateDur = (step == 1) ? 0.34f : ((step == 2) ? 0.38f : 0.68f);
        player.impactFired = false;
        player.comboQueued = false;
        player.swingToken++;
        player.nextComboStep = (step % 3) + 1;
        player.comboWindowTimer = 0.65f;
        player.dashStart = player.pos;

        // Soft magnetic lunge toward nearest enemy (classic Tales / action RPG feel!)
        int tgt = FindNearestEnemy(player.pos, 6.5f);
        float yr = player.yawDeg * DEG2RAD;
        Vector3 fwd = { std::sin(yr), 0.0f, std::cos(yr) };
        float lunge = (step == 1) ? 1.35f : ((step == 2) ? 1.15f : 1.75f);
        if (tgt >= 0)
        {
            float d = std::hypot(enemies[tgt].pos.x - player.pos.x, enemies[tgt].pos.z - player.pos.z);
            lunge = std::clamp(d - 1.05f, 0.25f, lunge + 1.2f);
        }
        player.dashEnd = ClampArena(Vector3Add(player.pos, Vector3Scale(fwd, lunge)));
        if (player.heroIdx == 0)
        {
            // Ibuki v2 dedicated 7-clip combat suite: 2=Combo1_Slash, 3=Combo2_Reverse, 4=Combo3_Benitsuki
            player.clip = (step == 1) ? 2 : ((step == 2) ? 3 : 4);
        }
        else
        {
            player.clip = (step == 3) ? 3 : 2;
        }
        if (step == 3)
        {
            ShowBanner(
                player.heroIdx == 0 ? "BENITSUKI FINISHER" : "AZURE CLEAVE",
                "3-Hit Combo Finisher - Heavy Hitstop & Slow-Mo",
                player.heroIdx == 0 ? Color{ 255, 68, 102, 255 } : Color{ 72, 214, 255, 255 },
                1.05f);
        }
    }

    void RequestIaiDash()
    {
        if (player.state == ACT_MYSTIC_ARTE) return;
        FaceNearestOrKeep(12.0f);
        player.state = ACT_IAI_DASH;
        player.stateTime = 0.0f;
        player.stateDur = 0.72f;
        player.impactFired = false;
        player.swingToken++;
        player.dashStart = player.pos;
        float yr = player.yawDeg * DEG2RAD;
        Vector3 fwd = { std::sin(yr), 0.0f, std::cos(yr) };
        player.dashEnd = ClampArena(Vector3Add(player.pos, Vector3Scale(fwd, 5.8f)));
        player.clip = (player.heroIdx == 0) ? 5 : 2; // Ibuki v2: 5=Iai_Flash!
        ShowBanner(
            player.heroIdx == 0 ? "SHUNSEN: CRIMSON IAI" : "GALE FLASH STEP",
            "Anticipation -> Afterimage Dash -> Delayed Cross Detonation!",
            player.heroIdx == 0 ? Color{ 255, 82, 118, 255 } : Color{ 88, 224, 255, 255 },
            1.4f);
    }

    void RequestSpearWave()
    {
        if (player.state == ACT_MYSTIC_ARTE) return;
        FaceNearestOrKeep(12.0f);
        player.state = ACT_SPEAR_WAVE;
        player.stateTime = 0.0f;
        player.stateDur = 0.76f;
        player.impactFired = false;
        player.swingToken++;
        player.clip = (player.heroIdx == 0) ? 6 : 3; // Ibuki v2: 6=Spear_Summon!
        ShowBanner(
            player.heroIdx == 0 ? "ONI SPEAR BARRAGE (3x3)" : "AZURE JUDGEMENT WAVE",
            "Sequential Ground Eruption -> Chain Aerial Launch!",
            player.heroIdx == 0 ? Color{ 255, 64, 96, 255 } : Color{ 88, 218, 255, 255 },
            1.35f);
    }

    void RequestMysticArte()
    {
        if (player.state == ACT_MYSTIC_ARTE) return;
        FaceNearestOrKeep(14.0f);
        player.state = ACT_MYSTIC_ARTE;
        player.stateTime = 0.0f;
        player.stateDur = 3.25f; // 1.05s Cut-In + 0.80s Triple Blitz + 1.40s 5x5 Spear Climax!
        player.mysticPhase = 0;
        player.impactFired = false;
        player.swingToken++;
        player.dashStart = player.pos;
        player.clip = 3;
        cutinActive = true;
        cutinProgress = 0.0f;
        TriggerHitstop(0.0f, 0.22f, 0.34f,
            player.heroIdx == 0 ? Color{ 255, 72, 108, 255 } : Color{ 96, 228, 255, 255 });
        ShowBanner(
            player.heroIdx == 0 ? "MYSTIC ARTE: CRIMSON ECLIPSE" : "MYSTIC ARTE: AZURE JUDGEMENT",
            "Official Cut-In -> Triple Afterimage Blitz -> 5x5 Spear Climax!",
            player.heroIdx == 0 ? Color{ 255, 58, 92, 255 } : Color{ 78, 226, 255, 255 },
            3.2f);
    }

    void RequestDodge(Vector3 moveDir)
    {
        if (player.state == ACT_MYSTIC_ARTE) return;
        player.state = ACT_DODGE;
        player.stateTime = 0.0f;
        player.stateDur = 0.24f;
        player.dashStart = player.pos;
        Vector3 dir = (Vector3Length(moveDir) > 0.1f)
            ? Vector3Normalize(moveDir)
            : Vector3{ std::sin(player.yawDeg * DEG2RAD), 0.0f, std::cos(player.yawDeg * DEG2RAD) };
        player.yawDeg = std::atan2(dir.x, dir.z) * RAD2DEG;
        player.dashEnd = ClampArena(Vector3Add(player.pos, Vector3Scale(dir, 2.8f)));
        player.clip = 1;
        SpawnAfterimage(0.26f);
    }

    // Deterministic showcase simulator for headless --action-shot verification captures!
    void SimulateShowcasePreset(int shotId)
    {
        ResetArena();
        const float dt = 1.0f / 60.0f;
        if (shotId == 1)
        {
            // Shot 1: 3-Hit Combo Finisher impact frame with Benitsuki slash, white flash, damage popups & sparks!
            player.pos = { 0.0f, 0.0f, 2.2f };
            StartComboStep(1);
            for (int i = 0; i < 14; ++i) Step(dt, { 0, 0, 0 });
            StartComboStep(2);
            for (int i = 0; i < 14; ++i) Step(dt, { 0, 0, 0 });
            StartComboStep(3);
            for (int i = 0; i < 20; ++i) Step(dt, { 0, 0, 0 });
        }
        else if (shotId == 2)
        {
            // Shot 2: Iai Dash-Through with 5 crimson afterimages + delayed cross detonation!
            player.pos = { 0.0f, 0.0f, 3.0f };
            RequestIaiDash();
            for (int i = 0; i < 26; ++i) Step(dt, { 0, 0, 0 });
        }
        else if (shotId == 3)
        {
            // Shot 3: Oni Spear 3x3 wave launching enemies high into the air (aerial juggle!)
            player.pos = { 0.0f, 0.0f, 2.8f };
            RequestSpearWave();
            for (int i = 0; i < 34; ++i) Step(dt, { 0, 0, 0 });
        }
        else if (shotId == 4)
        {
            // Shot 4: Mystic Arte Climax (after cut-in -> triple blitz -> 5x5 spears + huge damage popups!)
            player.pos = { 0.0f, 0.0f, 3.6f };
            RequestMysticArte();
            for (int i = 0; i < 146; ++i) Step(dt, { 0, 0, 0 });
        }
        else if (shotId == 5 || shotId == 6)
        {
            // Shot 5: Ibuki Official Cut-In peak! Shot 6: Hilde Official Cut-In peak!
            player.heroIdx = (shotId == 6) ? 1 : 0;
            player.pos = { 0.0f, 0.0f, 3.2f };
            RequestMysticArte();
            for (int i = 0; i < 29; ++i) Step(dt, { 0, 0, 0 });
        }
    }

    void Step(float realDt, Vector3 moveInput)
    {
        realDt = std::clamp(realDt, 0.001f, 0.05f);

        // UI & screen timers always run in real time so HUD stays ultra-responsive during hitstop!
        if (arteBannerTimer > 0.0f) arteBannerTimer = std::max(0.0f, arteBannerTimer - realDt);
        if (screenFlashAlpha > 0.0f) screenFlashAlpha = std::max(0.0f, screenFlashAlpha - realDt * 4.5f);
        if (comboPopScale > 1.0f) comboPopScale = std::max(1.0f, comboPopScale - realDt * 4.2f);
        if (comboDecayTimer > 0.0f)
        {
            comboDecayTimer -= realDt;
            if (comboDecayTimer <= 0.0f) { comboHits = 0; comboDamage = 0; }
        }

        // Camera shake decay (real time!)
        if (shakeAmp > 0.001f)
        {
            shakeTime += realDt * 62.0f;
            shakeAmp = std::max(0.0f, shakeAmp - realDt * 1.85f);
        }

        // Enemy hit-shake & white flash tick even during hitstop so impacts feel alive and crisp!
        for (auto& e : enemies)
        {
            if (e.hitShakeTimer > 0.0f) e.hitShakeTimer = std::max(0.0f, e.hitShakeTimer - realDt);
            if (e.flashTimer > 0.0f) e.flashTimer = std::max(0.0f, e.flashTimer - realDt);
        }

        // 1. Hard Hitstop ("Stop" frame on heavy impact!)
        if (feel.hitstop && hitstopTimer > 0.0f)
        {
            hitstopTimer = std::max(0.0f, hitstopTimer - realDt);
            // Popups still drift slightly during hitstop so numbers feel snappy
            StepPopups(realDt * 0.25f);
            return;
        }

        // 2. Smooth Timescale / Slow-Mo ("Ma" & Finishers)
        if (feel.slowMoTiming && slowMoTimer > 0.0f)
        {
            slowMoTimer = std::max(0.0f, slowMoTimer - realDt);
            timeScale = slowMoTarget;
        }
        else
        {
            timeScale += (1.0f - timeScale) * std::min(1.0f, realDt * 14.0f);
        }
        float simDt = realDt * (feel.slowMoTiming ? timeScale : 1.0f);

        // Smooth camera director return
        float desiredLetterbox = (player.state == ACT_MYSTIC_ARTE && feel.cameraFx) ? 1.0f : 0.0f;
        float desiredDim = (player.state == ACT_MYSTIC_ARTE && feel.cameraFx) ? 0.62f : 0.0f;
        letterboxAmt += (desiredLetterbox - letterboxAmt) * std::min(1.0f, realDt * 10.0f);
        darkBackdropAmt += (desiredDim - darkBackdropAmt) * std::min(1.0f, realDt * 8.0f);
        if (player.state != ACT_MYSTIC_ARTE)
        {
            camZoomBias += (0.0f - camZoomBias) * std::min(1.0f, realDt * 7.0f);
            camYawOffset += (0.0f - camYawOffset) * std::min(1.0f, realDt * 6.5f);
            camPitchOffset += (0.0f - camPitchOffset) * std::min(1.0f, realDt * 6.5f);
            camFocusBlend += (0.0f - camFocusBlend) * std::min(1.0f, realDt * 7.0f);
        }

        if (player.comboWindowTimer > 0.0f) player.comboWindowTimer = std::max(0.0f, player.comboWindowTimer - simDt);

        StepPlayerAction(simDt, realDt, moveInput);
        StepEnemies(simDt);
        StepAfterimages(realDt);
        StepSparks(simDt);
        StepPopups(realDt);
    }

    Vector3 GetCameraShakeOffset() const
    {
        if (!feel.cameraFx || shakeAmp <= 0.001f) return { 0.0f, 0.0f, 0.0f };
        return {
            std::sin(shakeTime * 1.13f) * shakeAmp,
            std::cos(shakeTime * 1.71f) * shakeAmp * 0.7f,
            std::sin(shakeTime * 0.89f + 1.4f) * shakeAmp
        };
    }

private:
    std::mt19937 rng_;
    size_t ghostCursor_ = 0;
    size_t sparkCursor_ = 0;

    float Rand01()
    {
        return static_cast<float>(rng_() & 0xFFFFFFu) / 16777216.0f;
    }

    static Vector3 ClampArena(Vector3 p)
    {
        float r = std::hypot(p.x, p.z);
        if (r > 7.4f)
        {
            float s = 7.4f / r;
            p.x *= s;
            p.z *= s;
        }
        p.y = std::max(0.0f, p.y);
        return p;
    }

    void ShowBanner(const std::string& title, const std::string& sub, Color col, float dur)
    {
        arteBannerTitle = title;
        arteBannerSub = sub;
        arteBannerCol = col;
        arteBannerTimer = dur;
    }

    void TriggerHitstop(float sec, float shake, float flashAlpha = 0.0f, Color flashCol = RAYWHITE)
    {
        if (feel.hitstop) hitstopTimer = std::max(hitstopTimer, sec);
        if (feel.cameraFx) shakeAmp = std::max(shakeAmp, shake);
        if (flashAlpha > 0.0f && feel.afterimageFlash)
        {
            screenFlashAlpha = std::max(screenFlashAlpha, flashAlpha);
            screenFlashCol = flashCol;
        }
    }

    void TriggerSlowMo(float scale, float realSec)
    {
        if (!feel.slowMoTiming) return;
        slowMoTarget = scale;
        slowMoTimer = std::max(slowMoTimer, realSec);
    }

    void SpawnAfterimage(float life = 0.34f)
    {
        if (!feel.afterimageFlash) return;
        AfterimageGhost& g = ghosts[ghostCursor_];
        ghostCursor_ = (ghostCursor_ + 1) % ghosts.size();
        g.alive = true;
        g.heroType = player.heroIdx;
        g.pos = player.pos;
        g.yawDeg = player.yawDeg;
        g.clip = player.clip;
        g.frame = static_cast<int>(std::clamp(player.clipFrac >= 0.0f ? player.clipFrac : 0.45f, 0.0f, 1.0f) * 20.0f);
        g.age = 0.0f;
        g.life = life;
        g.tint = (player.heroIdx == 0) ? Color{ 255, 62, 102, 255 } : Color{ 76, 224, 255, 255 };
    }

    void SpawnSpark(Vector3 p, Vector3 v, Vector3 sc, Color col, float life, float grav = 9.0f, uint8_t mode = 0, Vector3 rot = { 0, 0, 0 })
    {
        HitSparkVox& s = sparks[sparkCursor_];
        sparkCursor_ = (sparkCursor_ + 1) % sparks.size();
        s.alive = true;
        s.pos = p;
        s.vel = v;
        s.scale = sc;
        s.color = col;
        s.age = 0.0f;
        s.life = life;
        s.gravity = grav;
        s.drag = (mode == 0) ? 2.8f : 0.0f;
        s.mode = mode;
        if (mode == 0)
        {
            s.rot = { Rand01() * 6.28f, Rand01() * 6.28f, Rand01() * 6.28f };
            s.avel = { (Rand01() - 0.5f) * 16.0f, (Rand01() - 0.5f) * 16.0f, (Rand01() - 0.5f) * 16.0f };
        }
        else
        {
            s.rot = rot;
            s.avel = { 0.0f, (mode == 2) ? 6.0f : 0.0f, 0.0f };
        }
    }

    void SpawnImpactBurst(Vector3 hitPos, Color mainCol, bool heavy)
    {
        // Crisp anime X-slash ribbons right at the point of blade contact!
        float yaw = Rand01() * 6.28f;
        float len = heavy ? 1.85f : 1.15f;
        float th = heavy ? 0.11f : 0.075f;
        SpawnSpark(hitPos, { 0, 0, 0 }, { len, th, th }, { 255, 252, 232, 255 }, heavy ? 0.19f : 0.13f, 0.0f, 1, { 0.35f, yaw, 0.58f });
        SpawnSpark(hitPos, { 0, 0, 0 }, { len * 0.85f, th, th }, mainCol, heavy ? 0.22f : 0.15f, 0.0f, 1, { -0.35f, yaw, -0.58f });

        int count = heavy ? 28 : 14;
        for (int k = 0; k < count; ++k)
        {
            float a = Rand01() * 2.0f * PI;
            float sp = (heavy ? 3.2f : 2.0f) + Rand01() * (heavy ? 5.2f : 3.2f);
            Vector3 v = { std::cos(a) * sp, 1.4f + Rand01() * (heavy ? 4.8f : 2.8f), std::sin(a) * sp };
            Color c = (k % 3 == 0) ? Color{ 255, 252, 224, 255 } : ((k % 4 == 0) ? Color{ 34, 24, 38, 255 } : mainCol);
            float sz = (heavy ? 0.095f : 0.068f) * (0.7f + Rand01() * 0.6f);
            SpawnSpark(hitPos, v, { sz, sz, sz }, c, 0.26f + Rand01() * 0.22f, 9.5f, 0);
        }
    }

    bool ApplyHitToEnemy(ActionEnemy& e, int dmg, Vector3 knockDir, float knockSpd, float launchVelY, bool crit, bool mystic, const char* tag = nullptr)
    {
        if (!e.alive) return false;
        e.hp -= static_cast<float>(dmg);
        e.flashTimer = feel.afterimageFlash ? (crit ? 0.14f : 0.09f) : 0.0f;
        e.hitShakeTimer = feel.afterimageFlash ? (crit ? 0.16f : 0.10f) : 0.0f;
        e.stunTimer = std::max(e.stunTimer, crit ? 0.65f : 0.38f);
        float weightScale = (e.kind == ENEMY_GOLEM) ? 0.35f : ((e.kind == ENEMY_WYVERN) ? 0.65f : 1.0f);
        e.vel.x = knockDir.x * knockSpd * weightScale;
        e.vel.z = knockDir.z * knockSpd * weightScale;
        if (launchVelY > 0.0f) e.vel.y = std::max(e.vel.y * 0.35f, launchVelY * weightScale);
        e.attackTimer = 0.0f;

        Color mainCol = (player.heroIdx == 0) ? Color{ 255, 72, 108, 255 } : Color{ 84, 222, 255, 255 };
        float hitY = (e.kind == ENEMY_WYVERN) ? 1.55f : ((e.kind == ENEMY_GOLEM) ? 1.25f : ((e.kind == ENEMY_SLIME) ? 0.45f : 0.85f));
        SpawnImpactBurst({ e.pos.x, e.pos.y + hitY, e.pos.z }, mainCol, crit || mystic);

        comboHits++;
        comboDamage += dmg;
        comboDecayTimer = 3.2f;
        comboPopScale = crit ? 1.55f : 1.32f;

        DamagePopup dp{};
        dp.worldPos = { e.pos.x + (Rand01() - 0.5f) * 0.4f, e.pos.y + 1.45f, e.pos.z };
        dp.amount = dmg;
        dp.critical = crit;
        dp.mystic = mystic;
        dp.tag = tag;
        dp.vx = (Rand01() - 0.5f) * 45.0f;
        popups.push_back(dp);

        if (e.hp <= 0.0f)
        {
            e.alive = false;
            e.respawnTimer = 2.0f;
            // Satisfying voxel shatter explosion on KO!
            for (int k = 0; k < 38; ++k)
            {
                float a = Rand01() * 2.0f * PI;
                float sp = 1.8f + Rand01() * 4.5f;
                Vector3 v = { std::cos(a) * sp, 2.0f + Rand01() * 4.8f, std::sin(a) * sp };
                Color c = (k % 2 == 0) ? mainCol : Color{ 44, 34, 52, 255 };
                SpawnSpark({ e.pos.x, e.pos.y + 0.7f, e.pos.z }, v, { 0.11f, 0.11f, 0.11f }, c, 0.45f + Rand01() * 0.30f, 11.0f, 0);
            }
        }
        return true;
    }

    int SweepHitArc(Vector3 origin, float yawDeg, float radius, float minDot, int dmg, float knock, float launchY, bool crit, bool mystic, const char* tag = nullptr)
    {
        float yr = yawDeg * DEG2RAD;
        Vector3 fwd = { std::sin(yr), 0.0f, std::cos(yr) };
        int hits = 0;
        for (auto& e : enemies)
        {
            if (!e.alive || e.hitToken == player.swingToken) continue;
            Vector3 toE = { e.pos.x - origin.x, 0.0f, e.pos.z - origin.z };
            float d = Vector3Length(toE);
            if (d > radius) continue;
            Vector3 dir = (d > 0.05f) ? Vector3Scale(toE, 1.0f / d) : fwd;
            if (d > 0.9f && Vector3DotProduct(fwd, dir) < minDot) continue;
            e.hitToken = player.swingToken;
            int rollDmg = dmg + static_cast<int>((Rand01() - 0.5f) * dmg * 0.14f);
            if (ApplyHitToEnemy(e, rollDmg, dir, knock, launchY, crit, mystic, tag)) ++hits;
        }
        return hits;
    }

    void StepPlayerAction(float simDt, float realDt, Vector3 moveInput)
    {
        if (player.state == ACT_FREE)
        {
            player.clipFrac = -1.0f;
            float mLen = Vector3Length(moveInput);
            if (mLen > 0.05f)
            {
                Vector3 dir = Vector3Scale(moveInput, 1.0f / mLen);
                player.pos = ClampArena(Vector3Add(player.pos, Vector3Scale(dir, 5.4f * simDt)));
                float targetYaw = std::atan2(dir.x, dir.z) * RAD2DEG;
                float diff = std::fmod(targetYaw - player.yawDeg + 540.0f, 360.0f) - 180.0f;
                player.yawDeg += diff * std::min(1.0f, simDt * 16.0f);
                player.clip = 1;
                player.moveAnimT += simDt * 1.35f;
            }
            else
            {
                player.clip = 0;
                player.moveAnimT += simDt;
            }
            return;
        }

        player.stateTime += simDt;
        float u = std::clamp(player.stateTime / std::max(0.001f, player.stateDur), 0.0f, 1.0f);

        if (player.state == ACT_DODGE)
        {
            float ease = 1.0f - (1.0f - u) * (1.0f - u);
            player.pos = Vector3Lerp(player.dashStart, player.dashEnd, ease);
            player.ghostAcc += realDt;
            if (player.ghostAcc >= 0.055f) { player.ghostAcc = 0.0f; SpawnAfterimage(0.24f); }
            if (u >= 1.0f) { player.state = ACT_FREE; player.clipFrac = -1.0f; }
            return;
        }

        if (player.state == ACT_COMBO1 || player.state == ACT_COMBO2)
        {
            bool is2 = (player.state == ACT_COMBO2);
            // Anticipation (0..0.22) -> Snap lunge & slash (0.22..0.58) -> Follow-through (0.58..1.0)
            if (u < 0.22f)
            {
                player.clipFrac = is2 ? (0.30f * (u / 0.22f)) : (0.24f * (u / 0.22f));
            }
            else if (u < 0.58f)
            {
                float lu = (u - 0.22f) / 0.36f;
                float ease = 1.0f - (1.0f - lu) * (1.0f - lu) * (1.0f - lu);
                player.pos = Vector3Lerp(player.dashStart, player.dashEnd, ease);
                player.clipFrac = 0.28f + 0.45f * lu;
                if (!player.impactFired && lu >= 0.38f)
                {
                    player.impactFired = true;
                    SpawnAfterimage(0.24f);
                    int hits = SweepHitArc(player.pos, player.yawDeg, 2.7f, -0.15f,
                        is2 ? 320 : 240, is2 ? 3.8f : 2.6f, is2 ? 3.4f : 0.8f, false, false, is2 ? "SLASH!" : nullptr);
                    if (hits > 0)
                    {
                        TriggerHitstop(is2 ? 0.068f : 0.052f, is2 ? 0.14f : 0.09f, 0.10f, RAYWHITE);
                        if (feel.cameraFx) camZoomBias = std::min(camZoomBias, -0.35f);
                    }
                }
            }
            else
            {
                player.clipFrac = 0.73f + 0.27f * ((u - 0.58f) / 0.42f);
                if (player.comboQueued && u >= 0.66f)
                {
                    StartComboStep(is2 ? 3 : 2);
                    return;
                }
            }
            if (u >= 1.0f) { player.state = ACT_FREE; player.clipFrac = -1.0f; }
            return;
        }

        if (player.state == ACT_COMBO3)
        {
            // "Ma" (0..0.28 coiled windup with subtle zoom!) -> Explosive Finisher (0.28..0.62) -> Zanshin follow-through
            if (u < 0.28f)
            {
                float wu = u / 0.28f;
                player.clipFrac = 0.25f * wu;
                if (feel.cameraFx) camZoomBias = -0.55f * wu;
                if (wu > 0.2f && wu < 0.8f && Rand01() < 0.45f)
                {
                    Color c = (player.heroIdx == 0) ? Color{ 255, 72, 108, 255 } : Color{ 84, 222, 255, 255 };
                    SpawnSpark(
                        { player.pos.x + (Rand01() - 0.5f) * 0.9f, player.pos.y + 0.5f + Rand01() * 0.7f, player.pos.z + (Rand01() - 0.5f) * 0.9f },
                        { 0.0f, 1.8f, 0.0f }, { 0.06f, 0.06f, 0.06f }, c, 0.18f, 0.0f, 0);
                }
            }
            else if (u < 0.62f)
            {
                float lu = (u - 0.28f) / 0.34f;
                float ease = 1.0f - (1.0f - lu) * (1.0f - lu) * (1.0f - lu);
                player.pos = Vector3Lerp(player.dashStart, player.dashEnd, ease);
                player.clipFrac = 0.25f + 0.50f * lu;
                if (!player.impactFired && lu >= 0.22f)
                {
                    player.impactFired = true;
                    SpawnAfterimage(0.35f);
                    if (onTriggerVfx)
                    {
                        // Ibuki: Benitsuki Slash (0), Hilde: Azure Cross (6)
                        onTriggerVfx(player.heroIdx == 0 ? 0 : 6, player.pos, player.yawDeg);
                    }
                    int hits = SweepHitArc(player.pos, player.yawDeg, 4.4f, -0.10f,
                        780, 7.6f, 5.8f, true, false, "CRITICAL!");
                    TriggerHitstop(hits > 0 ? 0.125f : 0.04f, hits > 0 ? 0.28f : 0.12f, 0.24f,
                        player.heroIdx == 0 ? Color{ 255, 110, 130, 255 } : Color{ 130, 235, 255, 255 });
                    if (hits > 0) TriggerSlowMo(0.28f, 0.18f);
                }
            }
            else
            {
                player.clipFrac = 0.75f + 0.25f * ((u - 0.62f) / 0.38f);
            }
            if (u >= 1.0f) { player.state = ACT_FREE; player.clipFrac = -1.0f; }
            return;
        }

        if (player.state == ACT_IAI_DASH)
        {
            // Phase 1 (0..0.26): Quiet coiled crouch ("Ma" - breath before the flash!)
            // Phase 2 (0.26..0.48): Ultra-fast blade dash leaving 5 glowing afterimages & marking enemies!
            // Phase 3 (0.48..1.0): Sheathing / Zanshin pose -> marked enemies detonate 0.18s later!
            if (u < 0.26f)
            {
                float wu = u / 0.26f;
                player.clipFrac = 0.16f * wu;
                if (feel.cameraFx) camZoomBias = -0.70f * wu;
            }
            else if (u < 0.48f)
            {
                float du = (u - 0.26f) / 0.22f;
                float ease = 1.0f - (1.0f - du) * (1.0f - du);
                Vector3 prevPos = player.pos;
                player.pos = Vector3Lerp(player.dashStart, player.dashEnd, ease);
                player.clipFrac = 0.56f;

                player.ghostAcc += realDt;
                if (player.ghostAcc >= 0.024f) { player.ghostAcc = 0.0f; SpawnAfterimage(0.42f); }

                // Mark every enemy along the dash corridor for delayed detonation!
                for (auto& e : enemies)
                {
                    if (!e.alive || e.hitToken == player.swingToken) continue;
                    // Distance to segment prevPos -> player.pos
                    float d = std::hypot(e.pos.x - player.pos.x, e.pos.z - player.pos.z);
                    if (d < 2.25f)
                    {
                        e.hitToken = player.swingToken;
                        e.markedForDelayed = true;
                        e.delayedTimer = 0.22f; // Dramatic "Ma" before cross-slash bursts!
                        // Small initial graze hit + sharp glowing cross-cut mark lines (no blocky plate!)
                        ApplyHitToEnemy(e, 180, { 0, 0, 0 }, 0.4f, 0.0f, false, false, "MARKED!");
                        Color mc = (player.heroIdx == 0) ? Color{ 255, 68, 102, 255 } : Color{ 82, 224, 255, 255 };
                        float myaw = Rand01() * 3.14f;
                        SpawnSpark({ e.pos.x, e.pos.y + 0.92f, e.pos.z }, { 0, 0, 0 }, { 1.35f, 0.042f, 0.042f }, mc, 0.24f, 0.0f, 2, { 0.0f, myaw, 0.62f });
                        SpawnSpark({ e.pos.x, e.pos.y + 0.92f, e.pos.z }, { 0, 0, 0 }, { 1.35f, 0.042f, 0.042f }, { 255, 250, 224, 255 }, 0.24f, 0.0f, 2, { 0.0f, myaw, -0.62f });
                    }
                }
                if (!player.impactFired)
                {
                    player.impactFired = true;
                    if (onTriggerVfx) onTriggerVfx(player.heroIdx == 0 ? 0 : 5, player.dashStart, player.yawDeg);
                    TriggerHitstop(0.035f, 0.14f, 0.18f, RAYWHITE);
                }
                (void)prevPos;
            }
            else
            {
                // Cool Zanshin pose while marked enemies explode behind the hero!
                player.clipFrac = 0.84f;
            }
            if (u >= 1.0f) { player.state = ACT_FREE; player.clipFrac = -1.0f; }
            return;
        }

        if (player.state == ACT_SPEAR_WAVE)
        {
            if (u < 0.20f)
            {
                player.clipFrac = 0.25f * (u / 0.20f);
            }
            else
            {
                player.clipFrac = std::min(0.95f, 0.25f + 0.70f * ((u - 0.20f) / 0.80f));
                if (!player.impactFired)
                {
                    player.impactFired = true;
                    if (onTriggerVfx)
                    {
                        // Ibuki: Oni Spear Lv2 3x3 (2), Hilde: Azure Cross (6)
                        onTriggerVfx(player.heroIdx == 0 ? 2 : 6, player.pos, player.yawDeg);
                    }
                    float yr = player.yawDeg * DEG2RAD;
                    Vector3 fwd = { std::sin(yr), 0.0f, std::cos(yr) };
                    int hits = 0;
                    for (auto& e : enemies)
                    {
                        if (!e.alive) continue;
                        Vector3 rel = { e.pos.x - player.pos.x, 0.0f, e.pos.z - player.pos.z };
                        float along = rel.x * fwd.x + rel.z * fwd.z;
                        float side = std::fabs(rel.x * (-fwd.z) + rel.z * fwd.x);
                        if (along >= 0.4f && along <= 5.2f && side <= 2.4f)
                        {
                            if (ApplyHitToEnemy(e, 540, fwd, 2.2f, 7.6f, true, false, "LAUNCH!")) ++hits;
                        }
                    }
                    TriggerHitstop(hits > 0 ? 0.095f : 0.04f, 0.24f, 0.20f,
                        player.heroIdx == 0 ? Color{ 255, 90, 120, 255 } : Color{ 110, 232, 255, 255 });
                    if (hits > 0) TriggerSlowMo(0.40f, 0.16f);
                }
            }
            if (u >= 1.0f) { player.state = ACT_FREE; player.clipFrac = -1.0f; }
            return;
        }

        if (player.state == ACT_MYSTIC_ARTE)
        {
            // Tales-of-inspired 4-Act Cinematic Mystic Arte!
            // Act 0 (0.00..1.05s): OFFICIAL 2D ANIME CUT-IN + arena time-freeze + dramatic zoom orbit!
            // Act 1 (1.05..1.85s): Triple high-speed blitz dashes across the enemy cluster with afterimages!
            // Act 2 (1.85..3.25s): Center climax -> 5x5 Oni Spear Barrage + mega hitstop + 0.22x slow-mo!
            constexpr float kCutinDur = 1.05f;
            float t = player.stateTime;
            if (t < kCutinDur)
            {
                cutinActive = true;
                cutinProgress = std::clamp(t / kCutinDur, 0.0f, 1.0f);
                float k = cutinProgress;
                player.clip = (player.heroIdx == 0) ? 5 : 3; // Ibuki v2: low coiled Iai stance during cut-in!
                player.clipFrac = 0.16f + 0.12f * k;
                if (feel.cameraFx)
                {
                    camZoomBias = -3.8f * (1.0f - (1.0f - std::min(1.0f, k * 2.4f)) * (1.0f - std::min(1.0f, k * 2.4f)));
                    camYawOffset = 52.0f * k;
                    camPitchOffset = -11.0f * std::min(1.0f, k * 2.0f);
                    camFocusOverride = { player.pos.x, player.pos.y + 0.98f, player.pos.z };
                    camFocusBlend = std::min(1.0f, k * 3.0f);
                }
                // Fire a crisp exit flash right as the cut-in slices off into Act 1!
                if (k > 0.90f && player.mysticPhase == 0)
                {
                    player.mysticPhase = 1;
                    TriggerHitstop(0.0f, 0.20f, 0.36f, RAYWHITE);
                }
                if (Rand01() < 0.75f)
                {
                    float a = Rand01() * 6.28f;
                    float rad = 1.35f * (1.0f - k * 0.45f);
                    Color c = (player.heroIdx == 0) ? Color{ 255, 68, 108, 255 } : Color{ 84, 224, 255, 255 };
                    SpawnSpark(
                        { player.pos.x + std::cos(a) * rad, player.pos.y + 0.2f + Rand01() * 1.2f, player.pos.z + std::sin(a) * rad },
                        { -std::cos(a) * 2.8f, 2.4f, -std::sin(a) * 2.8f }, { 0.08f, 0.08f, 0.08f }, c, 0.22f, 0.0f, 0);
                }
            }
            else if (t < kCutinDur + 0.80f)
            {
                cutinActive = false;
                cutinProgress = 0.0f;
                // 3 chained high-speed blitz strikes (each 0.265s)
                float bt = t - kCutinDur;
                int sub = std::clamp(static_cast<int>(bt / 0.265f), 0, 2);
                float su = std::clamp((bt - sub * 0.265f) / 0.265f, 0.0f, 1.0f);
                static const Vector3 kWaypoints[4] = {
                    {  0.0f, 0.0f,  2.8f },
                    { -2.5f, 0.0f, -0.6f },
                    {  2.5f, 0.0f, -0.8f },
                    {  0.0f, 0.0f,  2.4f }
                };
                if (player.mysticPhase <= sub + 1)
                {
                    player.mysticPhase = sub + 2;
                    player.swingToken++;
                    player.dashStart = player.pos;
                    player.dashEnd = kWaypoints[sub + 1];
                    float dx = player.dashEnd.x - player.dashStart.x;
                    float dz = player.dashEnd.z - player.dashStart.z;
                    player.yawDeg = std::atan2(dx, dz) * RAD2DEG;
                    if (onTriggerVfx) onTriggerVfx(player.heroIdx == 0 ? 0 : 5, player.dashStart, player.yawDeg);
                    int hits = SweepHitArc({ 0.0f, 0.0f, -0.3f }, player.yawDeg, 4.8f, -1.0f,
                        460, 1.4f, 4.2f, false, true, "BLITZ!");
                    if (hits > 0) TriggerHitstop(0.052f, 0.18f, 0.16f, RAYWHITE);
                }
                float ease = 1.0f - (1.0f - su) * (1.0f - su);
                player.pos = Vector3Lerp(player.dashStart, player.dashEnd, ease);
                // Ibuki v2 cycles through Combo1 -> Combo2 -> Combo3 across the 3 blitz dashes!
                player.clip = (player.heroIdx == 0) ? (2 + sub) : 2;
                player.clipFrac = 0.25f + 0.55f * su;
                player.ghostAcc += realDt;
                if (player.ghostAcc >= 0.03f) { player.ghostAcc = 0.0f; SpawnAfterimage(0.45f); }
                if (feel.cameraFx)
                {
                    camZoomBias = -1.2f;
                    camYawOffset = 52.0f - 52.0f * (bt / 0.80f);
                    camPitchOffset = -5.0f;
                    camFocusOverride = { 0.0f, 0.85f, 0.0f };
                    camFocusBlend = 0.85f;
                }
            }
            else
            {
                cutinActive = false;
                cutinProgress = 0.0f;
                // Act 2: Climax 5x5 Oni Spear Eruption + Super Hitstop + Slow-Mo Zanshin!
                player.clip = (player.heroIdx == 0) ? 6 : 3; // Ibuki v2: 6=Spear_Summon overhead slam!
                float cu = std::clamp((t - (kCutinDur + 0.80f)) / (player.stateDur - (kCutinDur + 0.80f)), 0.0f, 1.0f);
                player.clipFrac = 0.22f + 0.78f * cu;
                if (!player.impactFired)
                {
                    player.impactFired = true;
                    player.swingToken++;
                    player.yawDeg = 180.0f;
                    if (onTriggerVfx)
                    {
                        onTriggerVfx(player.heroIdx == 0 ? 3 : 6, player.pos, player.yawDeg);
                    }
                    int hits = 0;
                    for (auto& e : enemies)
                    {
                        if (!e.alive) continue;
                        Vector3 outDir = Vector3Normalize({ e.pos.x + 0.01f, 0.0f, e.pos.z + 0.5f });
                        if (ApplyHitToEnemy(e, 1850, outDir, 7.2f, 8.8f, true, true, "FINISHER!")) ++hits;
                    }
                    TriggerHitstop(0.165f, 0.42f, 0.38f,
                        player.heroIdx == 0 ? Color{ 255, 84, 118, 255 } : Color{ 120, 238, 255, 255 });
                    TriggerSlowMo(0.22f, 0.45f);
                }
                if (feel.cameraFx)
                {
                    camZoomBias = 1.6f * cu;
                    camYawOffset = -18.0f * cu;
                    camPitchOffset = 4.0f * cu;
                    camFocusOverride = { 0.0f, 0.9f, -0.8f };
                    camFocusBlend = 1.0f - cu * 0.5f;
                }
            }
            if (u >= 1.0f) { player.state = ACT_FREE; player.clipFrac = -1.0f; cutinActive = false; }
        }
    }

    void StepEnemies(float simDt)
    {
        for (auto& e : enemies)
        {
            if (!e.alive)
            {
                e.respawnTimer -= simDt;
                if (e.respawnTimer <= 0.0f)
                {
                    e.alive = true;
                    e.hp = e.maxHp;
                    e.vel = { 0, 0, 0 };
                    e.stunTimer = 0.0f;
                    e.markedForDelayed = false;
                    float a = Rand01() * 6.28f;
                    float r = 1.5f + Rand01() * 3.0f;
                    e.pos = { std::cos(a) * r, 0.0f, -0.6f + std::sin(a) * r };
                    // Respawn sparkle ring
                    SpawnSpark({ e.pos.x, 0.15f, e.pos.z }, { 0, 0, 0 }, { 1.1f, 0.06f, 1.1f }, { 96, 224, 255, 255 }, 0.32f, 0.0f, 2);
                }
                continue;
            }

            // Delayed Iai Cross Detonation ("Ma" payoff!)
            if (e.markedForDelayed)
            {
                e.delayedTimer -= simDt;
                if (e.delayedTimer <= 0.0f)
                {
                    e.markedForDelayed = false;
                    Vector3 outDir = Vector3Normalize({ e.pos.x - player.pos.x + 0.01f, 0.0f, e.pos.z - player.pos.z });
                    ApplyHitToEnemy(e, 960, outDir, 6.2f, 6.4f, true, false, "DETONATE!");
                    TriggerHitstop(0.135f, 0.32f, 0.28f,
                        player.heroIdx == 0 ? Color{ 255, 76, 112, 255 } : Color{ 112, 232, 255, 255 });
                    TriggerSlowMo(0.26f, 0.22f);
                }
            }

            // Physics: knockback + aerial juggle gravity + ground bounce dust!
            if (e.pos.y > 0.001f || e.vel.y > 0.01f)
            {
                e.vel.y -= 21.0f * simDt;
                e.pos.y += e.vel.y * simDt;
                if (e.pos.y <= 0.0f)
                {
                    e.pos.y = 0.0f;
                    if (e.vel.y < -3.2f)
                    {
                        // Small crisp ground bounce + dust puff!
                        e.vel.y = -e.vel.y * 0.26f;
                        for (int k = 0; k < 6; ++k)
                        {
                            float a = Rand01() * 6.28f;
                            SpawnSpark({ e.pos.x, 0.08f, e.pos.z }, { std::cos(a) * 1.6f, 1.1f, std::sin(a) * 1.6f },
                                { 0.08f, 0.08f, 0.08f }, { 52, 46, 62, 255 }, 0.26f, 5.0f, 0);
                        }
                    }
                    else
                    {
                        e.vel.y = 0.0f;
                    }
                }
            }

            float drag = (e.pos.y > 0.05f) ? std::exp(-1.8f * simDt) : std::exp(-7.5f * simDt);
            e.vel.x *= drag;
            e.vel.z *= drag;
            e.pos.x += e.vel.x * simDt;
            e.pos.z += e.vel.z * simDt;
            e.pos = ClampArena(e.pos);

            if (e.stunTimer > 0.0f)
            {
                e.stunTimer = std::max(0.0f, e.stunTimer - simDt);
                e.clip = 0;
            }
            else if (e.attackTimer > 0.0f)
            {
                e.attackTimer -= simDt;
                e.animT += simDt;
                // Trigger each monster's signature attack particle tell near peak!
                if (!e.attackVfxFired && e.attackTimer < 0.72f)
                {
                    e.attackVfxFired = true;
                    float eyr = e.yawDeg * DEG2RAD;
                    Vector3 efwd = { std::sin(eyr), 0.0f, std::cos(eyr) };
                    if (e.kind == ENEMY_WYVERN && e.clip == 3)
                    {
                        // Wyvern Fireball Spit burst from mid-air mouth!
                        Vector3 mouth = { e.pos.x + efwd.x * 1.1f, e.pos.y + 1.55f, e.pos.z + efwd.z * 1.1f };
                        for (int k = 0; k < 14; ++k)
                        {
                            Vector3 v = { efwd.x * (5.2f + Rand01() * 2.5f) + (Rand01() - 0.5f) * 1.2f, -1.1f + (Rand01() - 0.5f) * 1.0f, efwd.z * (5.2f + Rand01() * 2.5f) + (Rand01() - 0.5f) * 1.2f };
                            SpawnSpark(mouth, v, { 0.14f, 0.14f, 0.14f }, (k % 2 == 0) ? Color{ 255, 244, 180, 255 } : Color{ 255, 86, 62, 255 }, 0.42f, 1.5f, 0);
                        }
                    }
                    else if (e.kind == ENEMY_SLIME && e.clip == 3)
                    {
                        // Slime Mucus Spit blobs!
                        Vector3 mouth = { e.pos.x + efwd.x * 0.55f, e.pos.y + 0.42f, e.pos.z + efwd.z * 0.55f };
                        for (int k = 0; k < 10; ++k)
                        {
                            Vector3 v = { efwd.x * (3.8f + Rand01() * 2.0f) + (Rand01() - 0.5f) * 0.9f, 1.8f + Rand01() * 1.4f, efwd.z * (3.8f + Rand01() * 2.0f) + (Rand01() - 0.5f) * 0.9f };
                            SpawnSpark(mouth, v, { 0.10f, 0.10f, 0.10f }, { 92, 224, 255, 255 }, 0.44f, 7.5f, 0);
                        }
                    }
                    else if (e.kind == ENEMY_GOLEM && e.clip == 3)
                    {
                        // Golem DoubleSlam ground shockwave dust!
                        Vector3 imp = { e.pos.x + efwd.x * 1.15f, 0.10f, e.pos.z + efwd.z * 1.15f };
                        for (int k = 0; k < 16; ++k)
                        {
                            float a = k * (2.0f * PI / 16.0f);
                            SpawnSpark(imp, { std::cos(a) * 4.2f, 1.8f + Rand01() * 1.6f, std::sin(a) * 4.2f },
                                { 0.13f, 0.13f, 0.13f }, (k % 3 == 0) ? Color{ 92, 224, 255, 255 } : Color{ 44, 38, 52, 255 }, 0.40f, 8.5f, 0);
                        }
                    }
                }
                if (e.attackTimer <= 0.0f) { e.clip = 0; e.animT = 0.0f; }
            }
            else
            {
                // Gentle stalking & periodic showcase of each monster's unique attacks!
                float dx = player.pos.x - e.pos.x;
                float dz = player.pos.z - e.pos.z;
                float d = std::hypot(dx, dz);
                if (d > 0.1f)
                {
                    float wantYaw = std::atan2(dx, dz) * RAD2DEG;
                    float diff = std::fmod(wantYaw - e.yawDeg + 540.0f, 360.0f) - 180.0f;
                    e.yawDeg += diff * std::min(1.0f, simDt * 5.0f);
                }
                float prefDist = (e.kind == ENEMY_WYVERN) ? 4.2f : ((e.kind == ENEMY_GOLEM) ? 3.2f : 2.5f);
                e.attackCooldown -= simDt;
                if (d > prefDist && player.state != ACT_MYSTIC_ARTE)
                {
                    float spd = (e.kind == ENEMY_GOLEM) ? 0.95f : ((e.kind == ENEMY_WYVERN) ? 1.85f : ((e.kind == ENEMY_SLIME) ? 1.15f : 1.35f));
                    e.pos.x += (dx / d) * spd * simDt;
                    e.pos.z += (dz / d) * spd * simDt;
                    e.clip = 1;
                }
                else if (e.attackCooldown <= 0.0f && player.state != ACT_MYSTIC_ARTE)
                {
                    // Alternate between Attack1 (clip 2) and Attack2 (clip 3) so all custom rigs show off!
                    e.clip = (Rand01() < 0.5f) ? 2 : 3;
                    e.animT = 0.0f;
                    e.attackTimer = (e.kind == ENEMY_GOLEM || e.kind == ENEMY_WYVERN) ? 1.75f : 1.25f;
                    e.attackVfxFired = false;
                    e.attackCooldown = 2.6f + Rand01() * 2.2f;
                }
                else
                {
                    e.clip = 0;
                }
                e.animT += simDt;
            }
        }
    }

    void StepAfterimages(float realDt)
    {
        for (auto& g : ghosts)
        {
            if (!g.alive) continue;
            g.age += realDt;
            if (g.age >= g.life) g.alive = false;
        }
    }

    void StepSparks(float simDt)
    {
        for (auto& s : sparks)
        {
            if (!s.alive) continue;
            s.age += simDt;
            if (s.age >= s.life) { s.alive = false; continue; }
            if (s.mode == 0)
            {
                float dr = std::exp(-s.drag * simDt);
                s.vel.x *= dr;
                s.vel.z *= dr;
                s.vel.y = s.vel.y * dr - s.gravity * simDt;
                s.pos = Vector3Add(s.pos, Vector3Scale(s.vel, simDt));
                if (s.pos.y < 0.04f) { s.pos.y = 0.04f; s.vel.y = std::fabs(s.vel.y) * 0.35f; }
                s.rot = Vector3Add(s.rot, Vector3Scale(s.avel, simDt));
            }
            else if (s.mode == 2)
            {
                s.rot.y += s.avel.y * simDt;
            }
        }
    }

    void StepPopups(float realDt)
    {
        for (size_t i = 0; i < popups.size(); )
        {
            popups[i].age += realDt;
            popups[i].worldPos.y += realDt * (1.25f * std::max(0.15f, 1.0f - popups[i].age / popups[i].life));
            if (popups[i].age >= popups[i].life) popups.erase(popups.begin() + static_cast<ptrdiff_t>(i));
            else ++i;
        }
    }
};

} // namespace action_lab
