// Reads the JSON part of a house.glb directly: each node's extras (kind, id, floor, material
// slot, collide) and each mesh node's bounds as written by Python. The glTF importer makes the
// GameObjects; this is how the build knows what each one is, and how it checks the import.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace Interiors.Engine
{
    public sealed class GlbInfo
    {
        public sealed class Node
        {
            public string Name;
            public string Kind;
            public string Id;
            public int Floor;
            public string Slot;
            public bool Collide;
            public bool HasMesh;
            public Vector3 Min, Max; // glTF axes, from the POSITION accessor
        }

        public readonly Dictionary<string, Node> Nodes = new Dictionary<string, Node>();

        public static GlbInfo Read(string path)
        {
            byte[] bytes = File.ReadAllBytes(path);
            if (!BitConverter.IsLittleEndian) throw new NotSupportedException("big-endian machines are not supported");
            if (bytes.Length < 20 || BitConverter.ToUInt32(bytes, 0) != 0x46546C67)
                throw new InvalidDataException($"{path} is not a glTF binary (.glb)");
            int jsonLength = (int)BitConverter.ToUInt32(bytes, 12);
            if (BitConverter.ToUInt32(bytes, 16) != 0x4E4F534A)
                throw new InvalidDataException($"{path}: the first chunk is not JSON");
            var root = JObject.Parse(Encoding.UTF8.GetString(bytes, 20, jsonLength));

            var info = new GlbInfo();
            var meshes = root["meshes"] as JArray;
            var accessors = root["accessors"] as JArray;
            foreach (JObject n in root["nodes"] as JArray ?? new JArray())
            {
                var extras = n["extras"] as JObject;
                var node = new GlbInfo.Node
                {
                    Name = (string)n["name"] ?? "",
                    Kind = (string)extras?["kind"] ?? "",
                    Id = (string)extras?["id"] ?? "",
                    Floor = (int?)extras?["floor"] ?? 0,
                    Slot = (string)extras?["slot"] ?? "",
                    Collide = (bool?)extras?["collide"] ?? false,
                };
                if (n["mesh"] != null && meshes != null && accessors != null)
                {
                    var primitive = meshes[(int)n["mesh"]]["primitives"][0];
                    var position = accessors[(int)primitive["attributes"]["POSITION"]];
                    node.HasMesh = true;
                    node.Min = ToVector(position["min"]);
                    node.Max = ToVector(position["max"]);
                }
                info.Nodes[node.Name] = node;
            }
            return info;
        }

        static Vector3 ToVector(JToken t) => new Vector3((float)t[0], (float)t[1], (float)t[2]);
    }
}
