// scene.json (schema 1.x): what the engines need besides the geometry in house.glb.
// Made by the Python scene builder (interior_design.scene); spec: engine/SPEC.md.
// Read with Newtonsoft JSON. Field names are the JSON keys.
using System.Collections.Generic;
using UnityEngine;

namespace Interiors.Engine
{
    public class SceneFile
    {
        public string schema_version;
        public string project;
        public string source_file;
        public string status;            // "draft" or "confirmed"
        public string architecture_hash; // empty for a draft
        public string house_schema_version;
        public string house_sha256;
        public string geometry;          // "house.glb", next to scene.json
        public string geometry_sha256;
        public string units;
        public string up_axis;
        public List<SceneFloor> floors = new List<SceneFloor>();
        public List<SceneRoom> rooms = new List<SceneRoom>();
        public List<SceneVariant> variants = new List<SceneVariant>();
        public List<SceneCamera> cameras = new List<SceneCamera>();
        public SceneSpawn spawn;
        public SceneChecks checks;
        public List<string> assumptions = new List<string>();
        public List<string> warnings = new List<string>();
    }

    public class SceneSpawn
    {
        public int floor;  // level
        public float[] pos; // x, y, z (scene coordinates)
        public float yaw;   // degrees, counter-clockwise from +x seen from above
    }

    public class SceneFloor
    {
        public string id;
        public int level;
        public string label;
        public float elevation;
        public float height;
        public float[] shift;
        public string aligned_by;
        public SceneSpawn spawn;
    }

    public class SceneRoom
    {
        public string id;
        public int floor;
        public string name;      // "" when the drawing has no label
        public float[] label_pos;
        public float area_m2;
        public float[] box;
    }

    public class SceneLight
    {
        public string type;  // "ceiling"
        public string room;
        public float[] pos;
        public float kelvin;
        public float lumens;
    }

    public class SceneFurniture
    {
        public string asset;
        public string room;
        public float[] pos;
        public float yaw;
    }

    public class SceneVariant
    {
        public string id;    // "draft", or "v1" ... "v5"
        public string role;  // draft, main, close, contrast
        public string style;
        public Dictionary<string, string> materials = new Dictionary<string, string>(); // slot -> material id
        public List<SceneFurniture> furniture = new List<SceneFurniture>();
        public List<SceneLight> lights = new List<SceneLight>();
    }

    public class SceneCamera
    {
        public string room;
        public string kind; // "still" or "pano"
        public float[] pos;
        public float[] look_at;
    }

    public class SceneChecks
    {
        public int walls;
        public int openings;
        public float max_error_m;
        public string hash;
    }

    /// <summary>
    /// The one rule for positions. scene.json is metres, z up. house.glb is glTF, y up:
    /// a scene point (x, y, z) is (x, z, -y) there. glTFast turns glTF's right-handed axes
    /// into Unity's left-handed ones by negating x. So a scene point is (-x, z, -y) in Unity.
    /// HeadlessBuild checks this against the imported house on every build.
    /// </summary>
    public static class Coordinates
    {
        public static Vector3 GltfToUnity(Vector3 g) => new Vector3(-g.x, g.y, g.z);

        public static Vector3 SceneToUnity(float x, float y, float z) => GltfToUnity(new Vector3(x, z, -y));

        public static Vector3 SceneToUnity(float[] p) =>
            p != null && p.Length >= 3 ? SceneToUnity(p[0], p[1], p[2]) : Vector3.zero;

        /// <summary>A scene yaw (degrees, counter-clockwise from +x) as a Unity rotation.</summary>
        public static Quaternion YawToUnity(float yawDeg)
        {
            float a = yawDeg * Mathf.Deg2Rad;
            return Quaternion.LookRotation(SceneToUnity(Mathf.Cos(a), Mathf.Sin(a), 0f), Vector3.up);
        }
    }
}
