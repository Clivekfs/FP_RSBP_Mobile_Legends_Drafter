import streamlit as st
from neo4j import GraphDatabase
from PIL import Image, ImageDraw, ImageOps
import random
import os
import time
import base64
from io import BytesIO
from collections import Counter

def make_circle(img):
    mask = Image.new('L', img.size, 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0) + img.size, fill=255)
    output = ImageOps.fit(img, mask.size, centering=(0.5, 0.5))
    output.putalpha(mask)
    return output

def process_hero_display(pil_img, is_taken, is_banned, is_comfort):
    img = pil_img.copy()
    if is_taken:
        img = img.convert("RGBA")
        dark = Image.new('RGBA', img.size, (0, 0, 0, 150))
        img = Image.alpha_composite(img, dark)
    
    draw = ImageDraw.Draw(img)
    w, h = img.size
    if is_banned:
        draw.line((w*0.2, h*0.2, w*0.8, h*0.8), fill="#ff4d4d", width=6)
        draw.line((w*0.2, h*0.8, w*0.8, h*0.2), fill="#ff4d4d", width=6)
    if is_comfort:
        draw.ellipse((0, 0, 25, 25), fill="#00C853", outline="white", width=2)
    return img

def image_to_base64(image):
    buffered = BytesIO()
    image.save(buffered, format="PNG")
    return base64.b64encode(buffered.getvalue()).decode()

@st.cache_data
def create_hero_image(hero_id, name, meta_index):
    current_dir = os.path.dirname(os.path.abspath(__file__))
    folder_path = os.path.join(current_dir, "foto hero")
    extensions = ["jpg", "png", "jpeg", "webp"]
    
    try: clean_id = str(int(float(hero_id)))
    except: clean_id = str(hero_id).strip()

    if os.path.exists(folder_path):
        for ext in extensions:
            file_name = f"{clean_id}.{ext}"
            file_path = os.path.join(folder_path, file_name)
            if os.path.exists(file_path):
                try:
                    img = Image.open(file_path).convert('RGBA')
                    img = img.resize((100, 100))
                    return make_circle(img) 
                except: pass 

    if name == "SKIP": return Image.new('RGBA', (100,100), (30,30,30,0))
    img = Image.new('RGBA', (100, 100), (0,0,0,0))
    draw = ImageDraw.Draw(img)
    random.seed(name) 
    color = (random.randint(30,60), random.randint(30,60), random.randint(40,80))
    draw.ellipse((5, 5, 95, 95), fill=color)
    
    try: meta_val = float(meta_index)
    except: meta_val = 0.0
    if meta_val >= 30: draw.ellipse((5, 5, 95, 95), outline="#FFD700", width=3)

    text = name[:2].upper() if len(name) > 1 else name.upper()
    draw.text((35, 40), text, fill="white")
    return img

URI = "bolt://localhost:7687"
AUTH = ("neo4j", "password")

@st.cache_resource
def get_driver():
    try: return GraphDatabase.driver(URI, auth=AUTH, encrypted=False)
    except: return None

driver = get_driver()

def get_all_hero_names():
    if driver:
        with driver.session() as session:
            res = session.run("MATCH (h:Hero) RETURN h.name as name ORDER BY h.name")
            return [r['name'] for r in res]
    return []

def get_heroes_data(role_filter="All", search_query=""):
    query = """
    MATCH (h:Hero) 
    RETURN h.id AS id, h.name AS name, h.role AS role, h.lane AS lane, h.specialty AS specialty, 
           toFloat(coalesce(h.metaIndex, 0)) AS meta
    """
    heroes = []
    if driver:
        with driver.session() as session:
            for r in session.run(query):
                roles = r['role'] if r['role'] else []
                lanes = r['lane'] if r['lane'] else []
                specs = r['specialty'] if r['specialty'] else []
                
                role_match = (role_filter == "All" or role_filter in roles)
                name_match = (search_query.lower() in r['name'].lower()) if search_query else True
                
                if role_match and name_match:
                    heroes.append({
                        "id": r['id'], "name": r['name'], 
                        "role": roles, "lane": lanes,
                        "specialty": specs, "metaIndex": float(r['meta'])
                    })
    return sorted(heroes, key=lambda x: x['metaIndex'], reverse=True)

def get_id_by_name(name, all_heroes):
    for h in all_heroes:
        if h['name'] == name: return h['id']
    return 0

STANDARD_POSITIONS = ["Exp Lane", "Gold Lane", "Mid Lane", "Roam", "Jungle"]

def get_taken_roles(team_list):
    roles = set()
    for h in team_list:
        if h and 'role' in h and len(h['role']) > 0: roles.add(h['role'][0]) 
    return roles

def get_missing_positions(team_list):
    filled_positions = set()
    for h in team_list:
        if h and 'lane' in h and h['lane']:
            filled_positions.add(h['lane'][0])
    missing = [p for p in STANDARD_POSITIONS if p not in filled_positions]
    return missing

SPECIALTY_RULES = {
    "Regen": ["Burst", "Anti-Heal"], "Burst": ["Durability", "Sustain"], "Crowd-Control": ["CC-Immunity", "Poke"], 
    "Poke": ["Strong-All-In", "Sustain"], "Engage": ["Disengage", "Crowd Control"], "Shield": ["Burst", "True Damage"],  
    "Push": ["Crowd Control", "Wave Clear"], "Hyper-Carry": ["Anti-Carry", "Lane-Bully"], "Durability" : ["Anti-Tank"],
    "Initiator" :["Zoner"], "Dive" : ["Anti-Dive", "Kite", "Disengage"], "Zoner" : ["In-And-Out", "Poke"], "Flanker" : ["Vision"]
}

COMBO_COUNTERS = [
    {"counter": "Lolita", "trigger_enemies": {"Kimmy", "Granger", "Chang'e", "Wanwan", "Cyclops"}, "min_count": 2, "bonus_score": 10.0},
    {"counter": "Diggie", "trigger_enemies": {"Atlas", "Tigreal", "Grock", "Johnson"}, "min_count": 1, "bonus_score": 10.0},
]

def get_recommendations(my_team, enemy_team, bans, my_side_color, current_turn_color, comfort_picks):
    taken = [h['name'] for h in my_team if h] + [h['name'] for h in enemy_team if h] + bans
    missing_lanes = get_missing_positions(my_team)
    is_my_turn = (my_side_color == current_turn_color)
    enemy_names_set = set([h['name'] for h in enemy_team if h])
    
    enemy_specialties = []
    if driver and enemy_team:
        q_spec = "MATCH (h:Hero) WHERE h.name IN $names RETURN h.specialty as specs"
        with driver.session() as sess:
            for res in sess.run(q_spec, names=list(enemy_names_set)):
                if res['specs']: enemy_specialties.extend(res['specs'])
    
    needed_counters = []
    for s in enemy_specialties:
        if s in SPECIALTY_RULES: needed_counters.extend(SPECIALTY_RULES[s])
    from collections import Counter
    needed_counts = Counter(needed_counters)

    query = """
    MATCH (c:Hero) WHERE NOT c.name IN $taken
    OPTIONAL MATCH (c)-[r1:COUNTERS]->(e:Hero) WHERE e.name IN $en
    OPTIONAL MATCH (c)-[r2:SYNERGIZES_WITH]->(t:Hero) WHERE t.name IN $my
    OPTIONAL MATCH (c)-[r3:BAD_WITH]->(tb:Hero) WHERE tb.name IN $my
    WITH c, sum(coalesce(r1.weight,1)) as cnt, sum(coalesce(r2.weight,1)) as syn, sum(coalesce(r3.weight,1)) as bad
    WITH c, cnt, syn, bad, toFloat(coalesce(c.metaIndex,0)) as meta
    RETURN c.id as id, c.name as name, c.role as role, c.lane as lane, c.specialty as specs, meta, cnt, syn, bad
    """
    
    recs = []
    if driver:
        with driver.session() as session:
            my_names = [h['name'] for h in my_team if h]
            en_names = [h['name'] for h in enemy_team if h]
            is_early_draft = len(my_names) < 2
            
            res = session.run(query, taken=taken, en=en_names, my=my_names)
            for r in res:

                hero_lanes = r['lane'] if r['lane'] else []
                matching_lanes = set(hero_lanes).intersection(set(missing_lanes))
                
                lane_score = 0
                is_lane_valid = False
                if len(my_names) < 5:
                    if matching_lanes: 
                        lane_score = 200.0 
                        is_lane_valid = True
                    else:
                        if not (is_early_draft and "Good-Flex" in (r['specs'] or [])):
                            lane_score = -500.0 #biar ga rekom hero yang main di lane yang sama
                
                base_score = (r['cnt']*1.5 + r['syn']*1.2 - r['bad']*2.0 + r['meta']*2.0)
                
                spec_bonus = 0
                for spec in (r['specs'] or []):
                    if spec in needed_counts: spec_bonus += (needed_counts[spec] * 2.5)

                combo_bonus = 0
                for rule in COMBO_COUNTERS:
                    if rule["counter"] == r['name']:
                        matches = rule["trigger_enemies"].intersection(enemy_names_set)
                        if len(matches) >= rule["min_count"]: combo_bonus += rule["bonus_score"]
                
                draft_bonus = 0
                if is_early_draft:
                    if "Good-Flex" in (r['specs'] or []): draft_bonus += 8.0
                    if "Safe-Blind" in (r['specs'] or []): draft_bonus += 8.0

                comfort_bonus = 0
                is_comfort = False
                if is_my_turn:
                    all_comfort_heroes = set()
                    for v in comfort_picks.values(): all_comfort_heroes.update(v)
                    if r['name'] in all_comfort_heroes:
                        is_comfort = True
                        if is_lane_valid or is_early_draft: comfort_bonus = 600.0 #Biar comfort pick rekomendasinya tertinggi
                        else: comfort_bonus = 0 

                final_score = base_score + spec_bonus + combo_bonus + draft_bonus + comfort_bonus + lane_score
                
                if final_score > -100: 
                    recs.append({
                        "id": r['id'], "name": r['name'], "score": round(final_score,2),
                        "metaIndex": r['meta'], "role": r['role'], "lane": r['lane'],
                        "is_comfort": is_comfort
                    })
    return sorted(recs, key=lambda x: x['score'], reverse=True)[:5]

def get_auto_pick_hero(target_team, taken):
    missing_lanes = get_missing_positions(target_team)
    candidates = []
    if missing_lanes:
        target_lane = random.choice(missing_lanes)
        if driver:
            query = "MATCH (h:Hero) WHERE $lane IN h.lane RETURN h.id as id, h.name as name, h.role as role, h.lane as lane, h.specialty as specialty, toFloat(coalesce(h.metaIndex, 0)) as meta"
            with driver.session() as s:
                res = s.run(query, lane=target_lane)
                candidates = [{"id": r['id'], "name": r['name'], "lane": r['lane'], "role": r['role'], "specialty": r['specialty'], "metaIndex": r['meta']} for r in res]
    
    if not candidates: candidates = get_heroes_data("All")
    avail = [h for h in candidates if h['name'] not in taken]
    if not avail:
        all_h = get_heroes_data("All")
        avail = [h for h in all_h if h['name'] not in taken]
    return random.choice(avail) if avail else None

st.set_page_config(page_title="Mobile Legends Drafter", layout="wide", initial_sidebar_state="expanded")

st.markdown("""
<style>
    /* PADDING ATAS AGAR TIDAK MEPET */
    .block-container { padding-top: 3.5rem; padding-bottom: 2rem; }
    
    .stApp { background-color: #121212; color: #e0e0e0; font-family: 'Segoe UI', sans-serif; }
    .team-container { background: #1a1a1a; padding: 15px; border-radius: 15px; border: 1px solid #333; position: relative; }
    
    .ban-container { display: flex; flex-direction: row; justify-content: center; gap: 8px; margin-bottom: 15px; margin-top: 10px; }
    .ban-circle { width: 45px; height: 45px; border-radius: 50%; background: #111; border: 2px solid #333; overflow: hidden; display: flex; align-items: center; justify-content: center; }
    .ban-circle img { width: 100%; height: 100%; object-fit: cover; filter: grayscale(100%); }

    .draft-slot { background: #252525; border: 1px solid #444; border-radius: 50px; height: 60px; margin-bottom: 8px; display: flex; align-items: center; padding-left: 5px; position: relative; overflow: hidden; }
    .draft-slot img { width: 50px; height: 50px; border-radius: 50%; margin-right: 10px; object-fit: cover; }
    .slot-text { font-weight: bold; font-size: 13px; color: #ccc; }
    .active-blue { border: 2px solid #4da6ff; box-shadow: 0 0 8px rgba(77, 166, 255, 0.4); }
    .active-red { border: 2px solid #ff4d4d; box-shadow: 0 0 8px rgba(255, 77, 77, 0.4); }

    .timer-display { font-size: 24px; font-weight: 800; text-align: center; background: #000; border-radius: 8px; padding: 5px; border: 2px solid #333; width: 100%; margin-top: 0px; }
    div[data-testid="stHorizontalBlock"] button { width: 100%; min-height: 50px; height: auto; white-space: normal; line-height: 1.2; padding: 5px; font-size: 11px; }
    div[data-testid="stColumn"] button { width: 100%; }
    
    /* FIX RED SIDE TIPIS: Beri min-height pada header */
    .team-header-blue { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; height: 50px; }
    .team-header-red { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; height: 50px; flex-direction: row-reverse; }
    .team-title { font-size: 20px; font-weight: bold; margin: 0; }
    
    /* TOMBOL RESET & CONFIG DITURUNKAN */
    .top-controls { margin-top: 35px; }
</style>
""", unsafe_allow_html=True)

if 'app_mode' not in st.session_state: st.session_state.app_mode = 'setup'
if 'user_side' not in st.session_state: st.session_state.user_side = "Blue Side"
if 'comfort_picks' not in st.session_state: st.session_state.comfort_picks = {}
if 'search_val' not in st.session_state: st.session_state.search_val = ""

SEQUENCE = [("Ban", "Blue"), ("Ban", "Red")] * 5 
SEQUENCE += [("Pick", "Blue"), ("Pick", "Red"), ("Pick", "Red"), ("Pick", "Blue"), 
             ("Pick", "Blue"), ("Pick", "Red"), ("Pick", "Red"), ("Pick", "Blue"), 
             ("Pick", "Blue"), ("Pick", "Red")]

if 'blue_team' not in st.session_state: st.session_state.blue_team = [None]*5
if 'red_team' not in st.session_state: st.session_state.red_team = [None]*5
if 'bans' not in st.session_state: st.session_state.bans = [] 
if 'turn_idx' not in st.session_state: st.session_state.turn_idx = 0
if 'start_time' not in st.session_state: st.session_state.start_time = time.time()

def handle_action(hero_obj=None, auto=False):
    if st.session_state.turn_idx >= len(SEQUENCE): return
    phase, side = SEQUENCE[st.session_state.turn_idx]
    
    if auto:
        if phase == "Ban": st.session_state.bans.append("SKIP"); st.toast(f"{side} Skip Ban", icon="⏩")
        else:
            taken = [h['name'] for h in st.session_state.blue_team if h] + \
                    [h['name'] for h in st.session_state.red_team if h] + st.session_state.bans
            target = st.session_state.blue_team if side == "Blue" else st.session_state.red_team
            pick = get_auto_pick_hero(target, taken)
            if pick:
                for i in range(5):
                    if target[i] is None: target[i] = pick; break
                st.toast(f"Auto: {pick['name']}", icon="🤖")
    else:
        if 'metaIndex' not in hero_obj: hero_obj['metaIndex'] = 0.0 
        
        if phase == "Ban": 
            st.session_state.bans.append(hero_obj['name'])
        else:
            target = st.session_state.blue_team if side == "Blue" else st.session_state.red_team
            lanes = hero_obj.get('lane', [])
            new_lane = lanes[0] if lanes else "None"
            current_lanes = set()
            for h in target:
                if h and 'lane' in h: current_lanes.add(h['lane'][0])
            
            if new_lane != "None" and new_lane in current_lanes:
                st.toast(f"⚠️ Posisi {new_lane} sudah terisi!", icon="⚠️")
            
            for i in range(5):
                if target[i] is None: target[i] = hero_obj; break

    st.session_state.search_val = "" 
    st.session_state.turn_idx += 1
    st.session_state.start_time = time.time()

def reset_draft():
    st.session_state.blue_team = [None]*5
    st.session_state.red_team = [None]*5
    st.session_state.bans = []
    st.session_state.turn_idx = 0
    st.session_state.start_time = time.time()
    st.session_state.search_val = ""
    st.rerun()

def reconfigure():
    st.session_state.app_mode = 'setup'
    st.rerun()

if st.session_state.app_mode == 'setup':
    st.title("🛡️ MOBA Team Configuration")
    st.write("Silakan atur preferensi tim Anda sebelum memulai Draft.")
    
    with st.container(border=True):
        col_setup1, col_setup2 = st.columns([1, 2])
        
        with col_setup1:
            st.subheader("1. Posisi Tim")
            sel_side = st.radio("Anda bermain di:", ["Blue Side (First Pick)", "Red Side (Counter Pick)"], index=0)
            user_side_color = "Blue" if "Blue" in sel_side else "Red"
            
        with col_setup2:
            st.subheader("2. Comfort Picks (Per Lane)")
            all_heroes = get_all_hero_names()
            
            comfort_dict = {}
            cols_lane = st.columns(2)
            with cols_lane[0]:
                comfort_dict['Exp Lane'] = st.multiselect("Exp Laners:", options=all_heroes, placeholder="Hero nyaman di Exp...")
                comfort_dict['Gold Lane'] = st.multiselect("Gold Laners:", options=all_heroes, placeholder="Hero nyaman di Gold...")
                comfort_dict['Mid Lane'] = st.multiselect("Mid Laners:", options=all_heroes, placeholder="Hero nyaman di Mid...")
            with cols_lane[1]:
                comfort_dict['Jungle'] = st.multiselect("Junglers:", options=all_heroes, placeholder="Hero nyaman di Jungle...")
                comfort_dict['Roam'] = st.multiselect("Roamers:", options=all_heroes, placeholder="Hero nyaman di Roam...")
        
        st.divider()
        if st.button("🚀 START DRAFTING", use_container_width=True, type="primary"):
            st.session_state.user_side = user_side_color
            st.session_state.comfort_picks = comfort_dict
            st.session_state.app_mode = 'draft'
            reset_draft()

elif st.session_state.app_mode == 'draft':
    
    curr_phase, curr_side = "Done", "None"
    if st.session_state.turn_idx < len(SEQUENCE):
        curr_phase, curr_side = SEQUENCE[st.session_state.turn_idx]
    
    c_head = st.container()
    with c_head:
        col_l, col_c, col_r = st.columns([1, 4, 1])
        with col_l:
            st.markdown("<div class='top-controls'></div>", unsafe_allow_html=True)
            if st.button("⬅️ Config"): reconfigure()
        with col_c:
            st.markdown(f"<h3 style='text-align:center; color:#888; margin:20px 0;'>TURN: <span style='color:{'#4da6ff' if curr_side=='Blue' else '#ff4d4d'}'>{curr_side} {curr_phase}</span></h3>", unsafe_allow_html=True)
        with col_r:
            st.markdown("<div class='top-controls'></div>", unsafe_allow_html=True)
            if st.button("🔄 Reset"): reset_draft()

    st.divider()

    col_blue, col_mid, col_red = st.columns([1.2, 3, 1.2])
    
    blue_bans = [b for i, b in enumerate(st.session_state.bans) if i % 2 == 0]
    red_bans = [b for i, b in enumerate(st.session_state.bans) if i % 2 != 0]
    taken_all = [h['name'] for h in st.session_state.blue_team if h] + \
                [h['name'] for h in st.session_state.red_team if h] + st.session_state.bans
    
    all_heroes_data = get_heroes_data("All")
    
    with col_blue:
        with st.container():
            st.markdown("""
            <div class='team-container'>
                <div class='team-header-blue'>
                    <div class='team-title' style='color:#4da6ff'>BLUE</div>
                    <div id='timer-blue' style='min-width:60px'></div> 
                </div>
            """, unsafe_allow_html=True)
            
            timer_blue_ph = st.empty()

            ban_html = "<div class='ban-container'>"
            for i in range(5):
                if i < len(blue_bans):
                    b_id = get_id_by_name(blue_bans[i], all_heroes_data)
                    img = create_hero_image(b_id, blue_bans[i], 0)
                    b64 = image_to_base64(img)
                    ban_html += f"<div class='ban-circle'><img src='data:image/png;base64,{b64}'></div>"
                else: ban_html += "<div class='ban-circle'></div>"
            ban_html += "</div>"
            st.markdown(ban_html, unsafe_allow_html=True)
            
            for i in range(5):
                h = st.session_state.blue_team[i]
                active = (curr_phase=="Pick" and curr_side=="Blue" and h is None and (i==0 or st.session_state.blue_team[i-1]))
                cls = "active-blue" if active else ""
                if h:
                    img = create_hero_image(h['id'], h['name'], h.get('metaIndex', 0))
                    b64 = image_to_base64(img)
                    st.markdown(f"<div class='draft-slot {cls}'><img src='data:image/png;base64,{b64}' /><div class='slot-text'>{h['name']}</div></div>", unsafe_allow_html=True)
                else:
                    st.markdown(f"<div class='draft-slot {cls}' style='justify-content:center'>PICK {i+1}</div>", unsafe_allow_html=True)
            
            st.markdown("</div>", unsafe_allow_html=True)

    with col_mid:
        if curr_phase != "Done":
            my = [h for h in (st.session_state.blue_team if curr_side=="Blue" else st.session_state.red_team) if h]
            en = [h for h in (st.session_state.red_team if curr_side=="Blue" else st.session_state.blue_team) if h]
            
            if curr_phase == "Ban":
                 st.warning("⛔ Bans Suggestion")
                 recs = [h for h in all_heroes_data if h['name'] not in taken_all][:5]
            else:
                 st.success(f"⭐ Picks Suggestion ({curr_side})")
                 recs = get_recommendations(my, en, st.session_state.bans, 
                                          st.session_state.user_side, curr_side, 
                                          st.session_state.comfort_picks)
            
            cols = st.columns(5)
            for i, r in enumerate(recs):
                if i < 5:
                    with cols[i]:
                        label = f"{r['name']}"
                        if r.get('is_comfort', False): label = f"💖 {r['name']}"
                        st.button(label, key=f"rec_{i}", on_click=handle_action, args=(r,))

        st.divider()
        fc1, fc2 = st.columns([1, 1])
        with fc1: 
            search_q = st.text_input("Search:", placeholder="Cari...", label_visibility="collapsed", key="search_val")
        with fc2: 
            role = st.selectbox("Role", ["All", "Tank", "Mage", "Marksman", "Assassin", "Fighter", "Support"], label_visibility="collapsed")

        flat_comfort = []
        for v in st.session_state.comfort_picks.values(): flat_comfort.extend(v)

        heroes = get_heroes_data(role, search_q) 
        chunk = 8
        for i in range(0, len(heroes), chunk):
            c = st.columns(chunk)
            for j, h in enumerate(heroes[i:i+chunk]):
                with c[j]:
                    is_taken = h['name'] in taken_all
                    is_banned = h['name'] in st.session_state.bans
                    is_comfort = h['name'] in flat_comfort
                    
                    raw_img = create_hero_image(h['id'], h['name'], h.get('metaIndex', 0))
                    final_img = process_hero_display(raw_img, is_taken, is_banned, is_comfort)
                    
                    st.image(final_img, width=60)
                    st.button(h['name'], key=f"btn_{h['name']}", disabled=is_taken, 
                              on_click=handle_action, args=(h,), use_container_width=True)

    with col_red:
        with st.container():
            st.markdown("""
            <div class='team-container'>
                <div class='team-header-red'>
                    <div class='team-title' style='color:#ff4d4d'>RED</div>
                    <div id='timer-red' style='min-width:60px'></div> 
                </div>
            """, unsafe_allow_html=True)
            
            timer_red_ph = st.empty()

            ban_html = "<div class='ban-container'>"
            for i in range(5):
                if i < len(red_bans):
                    b_id = get_id_by_name(red_bans[i], all_heroes_data)
                    img = create_hero_image(b_id, red_bans[i], 0)
                    b64 = image_to_base64(img)
                    ban_html += f"<div class='ban-circle'><img src='data:image/png;base64,{b64}'></div>"
                else: ban_html += "<div class='ban-circle'></div>"
            ban_html += "</div>"
            st.markdown(ban_html, unsafe_allow_html=True)
            
            for i in range(5):
                h = st.session_state.red_team[i]
                active = (curr_phase=="Pick" and curr_side=="Red" and h is None and (i==0 or st.session_state.red_team[i-1]))
                cls = "active-red" if active else ""
                if h:
                    img = create_hero_image(h['id'], h['name'], h.get('metaIndex', 0))
                    b64 = image_to_base64(img)
                    st.markdown(f"<div class='draft-slot {cls}'><img src='data:image/png;base64,{b64}' /><div class='slot-text'>{h['name']}</div></div>", unsafe_allow_html=True)
                else:
                    st.markdown(f"<div class='draft-slot {cls}' style='justify-content:center'>PICK {i+1}</div>", unsafe_allow_html=True)
            
            st.markdown("</div>", unsafe_allow_html=True)

    if curr_phase != "Done":
        while True:
            elapsed = time.time() - st.session_state.start_time
            rem = 30 - elapsed
            if rem <= 0:
                handle_action(auto=True)
                st.rerun()
                break
            
            color = "#ff4d4d" if rem <= 10 else "#00adb5"
            timer_html = f"<div style='font-size:24px; font-weight:bold; color:{color}; background:#222; padding:0 10px; border-radius:5px;'>{int(rem)}</div>"
            
            if curr_side == "Blue":
                timer_blue_ph.markdown(timer_html, unsafe_allow_html=True)
                timer_red_ph.empty()
            else:
                timer_red_ph.markdown(timer_html, unsafe_allow_html=True)
                timer_blue_ph.empty()
                
            time.sleep(1)