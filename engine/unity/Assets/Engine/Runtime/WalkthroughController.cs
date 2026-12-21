// First-person walkthrough. Press Play, click the Game view, then:
//   mouse = look, W A S D or arrows = walk, Shift = run, Esc = release the mouse,
//   1, 2, 3 ... = jump to that floor (1 = the lowest).
// Works with the Input System package or the old Input Manager, whichever the project uses.
using UnityEngine;
#if ENABLE_INPUT_SYSTEM
using UnityEngine.InputSystem;
#endif

namespace Interiors.Engine
{
    [RequireComponent(typeof(CharacterController))]
    public class WalkthroughController : MonoBehaviour
    {
        public float walkSpeed = 2.0f;
        public float runSpeed = 4.5f;
        public float lookSensitivity = 0.12f; // per pixel of mouse movement
        public float gravity = -9.81f;

        [Tooltip("Where the visitor arrives on each floor, lowest first. Set by the build.")]
        public Transform[] floorSpawns = new Transform[0];

        CharacterController cc;
        Transform cam;
        float pitch, verticalVel;

        void Awake()
        {
            cc = GetComponent<CharacterController>();
            var c = GetComponentInChildren<Camera>();
            cam = c != null ? c.transform : transform;
        }

        void Update()
        {
            if (!ReadInput(out bool click, out bool release, out bool run, out Vector2 look, out Vector2 move, out int floorKey))
                return;

            if (click) Cursor.lockState = CursorLockMode.Locked;
            if (release) Cursor.lockState = CursorLockMode.None;
            Cursor.visible = Cursor.lockState != CursorLockMode.Locked;

            if (floorKey >= 0 && floorKey < floorSpawns.Length && floorSpawns[floorKey] != null)
            {
                cc.enabled = false; // a CharacterController ignores position changes while enabled
                transform.SetPositionAndRotation(floorSpawns[floorKey].position, floorSpawns[floorKey].rotation);
                cc.enabled = true;
                verticalVel = 0f;
                return;
            }

            if (Cursor.lockState == CursorLockMode.Locked)
            {
                transform.Rotate(0f, look.x, 0f);
                pitch = Mathf.Clamp(pitch - look.y, -85f, 85f);
                cam.localEulerAngles = new Vector3(pitch, 0f, 0f);
            }

            Vector3 dir = (transform.right * move.x + transform.forward * move.y).normalized * (run ? runSpeed : walkSpeed);
            if (cc.isGrounded && verticalVel < 0f) verticalVel = -1f;
            verticalVel += gravity * Time.deltaTime;
            dir.y = verticalVel;
            cc.Move(dir * Time.deltaTime);
        }

        bool ReadInput(out bool click, out bool release, out bool run, out Vector2 look, out Vector2 move, out int floorKey)
        {
            floorKey = -1;
#if ENABLE_INPUT_SYSTEM
            var kb = Keyboard.current;
            var mouse = Mouse.current;
            click = release = run = false;
            look = move = Vector2.zero;
            if (kb == null || mouse == null) return false;
            click = mouse.leftButton.wasPressedThisFrame;
            release = kb.escapeKey.wasPressedThisFrame;
            run = kb.leftShiftKey.isPressed || kb.rightShiftKey.isPressed;
            look = mouse.delta.ReadValue() * lookSensitivity;
            if (kb.wKey.isPressed || kb.upArrowKey.isPressed) move.y += 1;
            if (kb.sKey.isPressed || kb.downArrowKey.isPressed) move.y -= 1;
            if (kb.dKey.isPressed || kb.rightArrowKey.isPressed) move.x += 1;
            if (kb.aKey.isPressed || kb.leftArrowKey.isPressed) move.x -= 1;
            Key[] digits = { Key.Digit1, Key.Digit2, Key.Digit3, Key.Digit4, Key.Digit5, Key.Digit6, Key.Digit7, Key.Digit8, Key.Digit9 };
            for (int i = 0; i < digits.Length; i++) if (kb[digits[i]].wasPressedThisFrame) floorKey = i;
            return true;
#else
            click = Input.GetMouseButtonDown(0);
            release = Input.GetKeyDown(KeyCode.Escape);
            run = Input.GetKey(KeyCode.LeftShift) || Input.GetKey(KeyCode.RightShift);
            look = new Vector2(Input.GetAxisRaw("Mouse X"), Input.GetAxisRaw("Mouse Y")) * lookSensitivity * 10f;
            move = new Vector2(Input.GetAxisRaw("Horizontal"), Input.GetAxisRaw("Vertical"));
            for (int i = 0; i < 9; i++) if (Input.GetKeyDown(KeyCode.Alpha1 + i)) floorKey = i;
            return true;
#endif
        }
    }
}
