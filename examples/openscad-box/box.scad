// A small box with a sliding lid. The lid slides out toward -y; a bump under it stops it before it comes off.
// The groove ceilings are at 45 degrees, so both parts print without supports (lid upside down).
// Export in the assembled position:  openscad --export-format binstl -D 'part="box"' -o box.stl box.scad
part = "box";
gap = 0.3;        // per side, from the fit table: fits.gap("slide", "PLA")
W = 40; D = 60; H = 24;
wall = 3; floor_t = 2;
lid_t = 2.4;
reach = 1.2;      // how far the lid goes into each wall
bump = 1;         // how far the stop bump hangs under the lid

lid_z = H - 2.5 - lid_t;            // underside of the lid
top = lid_z + lid_t;                // top of the lid
ceil = top - 0.02;                  // the 45 degree ceiling starts here; its corner contact reads as exactly 0.3
shelf = lid_z - 0.3;                // top of the front wall and floor of the grooves
inner = W/2 - wall;
side = inner + reach + 0.3;         // groove wall

module block(x0, x1, y0, y1, z0, z1) translate([x0, y0, z0]) cube([x1 - x0, y1 - y0, z1 - z0]);
module along_y(y0, y1) translate([0, y1, 0]) rotate([90, 0, 0]) linear_extrude(y1 - y0) children();

module box() difference() {
    block(-W/2, W/2, -D/2, D/2, 0, H);
    block(-inner, inner, -D/2 + wall, D/2 - wall, floor_t, H + 1);                  // inside
    block(-inner, inner, -D/2 - 1, -D/2 + wall, shelf, H + 1);                      // front opening
    along_y(-D/2 - 1, D/2 - wall)                                                   // grooves, open at the front
        polygon([[-side, shelf], [side, shelf], [side, ceil], [inner, ceil + side - inner],
                 [-inner, ceil + side - inner], [-side, ceil]]);
}

module lid() {
    half = inner + reach + 0.3 - gap;
    block(-half, half, -D/2, D/2 - wall - 0.3, lid_z, top);
    block(-4, 4, D/2 - wall - 9, D/2 - wall - 6, lid_z - bump, lid_z + 0.01);       // stop bump
}
// motion travel in assembly.json: bump front face (y 18) to front wall inner face (y -27) = 45 mm

if (part == "box") box(); else lid();
