// Self-test (prebuild.py --selftest), run once after game_init: checks the
// GM8 portability changes, writes selftest.log next to the game and quits.
// Needs selftest.sh's HTTP server on 127.0.0.1:8193.
var list, value, client, done, waited, body, player, character, cam;

global.selftestLog = file_text_open_write(working_directory + "/selftest.log");
global.selftestFails = 0;
global.selftestCount = 0;

// ds_list_turn moves the first value to the back and returns it.
list = ds_list_create();
ds_list_add(list, 1);
ds_list_add(list, 2);
ds_list_add(list, 3);
value = ds_list_turn(list);
selftest_check(value == 1, "ds_list_turn returns the first value");
selftest_check(ds_list_find_value(list, 2) == 1 and ds_list_size(list) == 3, "ds_list_turn moves it to the back");
ds_list_destroy(list);

// Damage source IDs are sent over the network: they must keep their order.
selftest_check(DAMAGE_SOURCE_NEEDLEGUN == 1, "DAMAGE_SOURCE_NEEDLEGUN is 1");
selftest_check(DAMAGE_SOURCE_KNIFE == 16, "DAMAGE_SOURCE_KNIFE is 16");
selftest_check(DAMAGE_SOURCE_GENERATOR_EXPLOSION == 26, "DAMAGE_SOURCE_GENERATOR_EXPLOSION is 26");
selftest_check(ds_list_size(global.damageSourceIcons) == 26, "26 damage source icons");
selftest_check(ds_list_find_value(global.damageSourceIcons, DAMAGE_SOURCE_KNIFE - 1) == KnifeKL, "knife icon matches its ID");

// The HTTP client object fetches a page.
client = http_new_get("http://127.0.0.1:8193/selftest");
selftest_check(instance_exists(client) and client.object_index == global.__HttpClient, "http_new_get makes an HttpClient instance");
done = false;
waited = 0;
while (not done and waited < 5000)
{
    done = http_step(client);
    if (not done)
    {
        sleep(10);
        waited += 10;
    }
}
selftest_check(done and http_status_code(client) == 200, "HTTP GET returns 200 (done " + string(done) + ", status " + string(http_status_code(client)) + ", state " + string(client.state) + ", error '" + client.error + "', " + string(waited) + " ms)");
body = http_response_body(client);
selftest_check(read_string(body, buffer_size(body)) == "gg2-selftest", "HTTP GET returns the page body");
http_destroy(client);

// The kill cam centres on the killer at the view size (here 16:9, 864x486).
view_wview[0] = 864;
view_hview[0] = 486;
player = instance_create(0, 0, HttpClient);
character = instance_create(0, 0, HttpClient);
character.x = 1000;
character.y = 500;
character.hp = 50;
character.maxHp = 100;
player.object = character;
player.sentry = -1;
player.name = "selftest";
global.myself = player;
cam = instance_create(0, 0, DeathCam);
cam.killedby = player;
cam.name = player.name;
cam.lastDamageSource = DAMAGE_SOURCE_RIFLE;
with (cam)
    event_perform(ev_alarm, 0);
selftest_check(view_xview[0] == 1000 - 432 and view_yview[0] == 500 - 243, "kill cam centres the view on the killer");
selftest_check(sprite_get_width(cam.DeathCamS) == 864 and sprite_get_height(cam.DeathCamS) == 486, "kill cam captures the whole view");
selftest_check(sprite_get_xoffset(cam.DeathCamS) == 432 and sprite_get_yoffset(cam.DeathCamS) == 243, "kill cam image is centred");
with (cam)
    instance_destroy();
with (player)
    instance_destroy();
with (character)
    instance_destroy();

file_text_write_string(global.selftestLog, "SELFTEST " + string(global.selftestCount - global.selftestFails) + "/" + string(global.selftestCount) + " passed");
file_text_writeln(global.selftestLog);
file_text_close(global.selftestLog);
game_end();
