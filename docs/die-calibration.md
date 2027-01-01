# Calibrating a die

One test bend tells the workbench how your bender, die and tube really
behave. You need a tape measure, an angle finder and a straightedge.

Calibrate again for each die, and whenever the tube's wall or material
changes.

## Make the test bend

1. Cut a straight piece about 900 mm (36 in) long. Square and deburr both
   ends, and measure it. Call one end A and the other B.
2. Put a mark roughly 400 mm (16 in) from end A.
3. Line the mark up on the bender the way you always do. Any reference
   point works, as long as you use the same one every time. Note which way
   end A points.
4. Bend to about 90 degrees and write down the angle the bender shows.
   Release the tube.

## Measure it

Select the Die in the tree and fill in its **Test Bend** properties.

| Property | What to enter |
|---|---|
| TestCutLength | Length of the straight piece |
| TestMark | End A to the mark |
| TestBenderAngle | Angle the bender showed |
| TestFinishedAngle | Angle the tube is really bent through, after release |
| TestLegA | End A to the outside of the other leg |
| TestLegB | End B to the outside of the other leg |

For the legs, hold a straightedge against the outside of one leg so that
it sticks out past the corner. Measure along the outside of the other leg,
from its end to the straightedge.

Some angle finders show the angle between the legs. The angle the tube is
bent through is 180 degrees minus that.

Also set **TubeOD** and **CenterlineRadius**. Use the radius stamped on the
die or given by its maker.

## What you get

| Result | Meaning |
|---|---|
| SpringbackPercent | How much further to bend than the finished angle |
| StretchPercent | How much the tube grows in a bend |
| MarkOffset | How far past your mark the bend really starts |

Tubes that use the die get corrected cut lengths, marks and bender angles.
The 3D shape does not change.

Example, with a 44.45 mm tube on a 139.7 mm die: a 900 mm piece marked at
400 mm, bent to 93 degrees on the bender, finishes at 90 degrees with legs
of 568 mm and 445 mm. That gives 3.33% springback, 3.91% stretch and a
6.1 mm mark offset.

## How accurate it is

- Reading the tape to about 1 mm and the angle to about 0.2 degrees gives
  cut lengths repeatable to about 2 mm for each 90 degree bend.
- Results are best near 90 degrees. If the real radius is 2% off the
  stamped one, a bend at another angle can land up to about 2.5 mm out of
  place.
- Springback is scaled in proportion to the angle. Some benders need more
  than that at small angles, so check shallow bends before moving on.
