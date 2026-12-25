Includes = {
	"constants.fxh"
	"standardfuncsgfx.fxh"
}

VertexStruct VS_INPUT {
	float4 position : POSITION;
	float4 uv : TEXCOORD0;
};
VertexStruct VS_OUTPUT {
	float4 projected : PDX_POSITION;
	float2 uv : TEXCOORD0;
	float3 world : TEXCOORD1;
};

VertexShader = {
	MainCode VertexShader
	[[
		VS_OUTPUT main( const VS_INPUT inputVertex )
		{
			VS_OUTPUT result;
			result.world = inputVertex.position.xyz;
			result.uv = inputVertex.uv.xy;
			result.projected = mul( ViewProjectionMatrix, float4( result.world, 1.0 ) );
			result.projected.z -= mul( ViewProjectionMatrix, float4( vCamLookAtDir * 0.05, 0.0 ) ).z;
			return result;
		}
	]]
}

PixelShader = {
	MainCode PixelShader
	[[
		// Bounds in adjacencies.csv map coordinates, including island links.
		bool OnBridge( float2 p, float4 bounds )
		{
			return all( p >= bounds.xy ) && all( p <= bounds.zw );
		}

		float4 main( VS_OUTPUT fragment ) : PDX_COLOR
		{
			float2 p = fragment.world.xz;
			bool covered =
				OnBridge( p, float4( 1834, 1471, 1856, 1524 ) ) || // Kyiv
				OnBridge( p, float4( 1976, 1328, 1985, 1338 ) ) || // Kaniv
				OnBridge( p, float4( 2057, 1262, 2073, 1287 ) ) || // Cherkasy
				OnBridge( p, float4( 2235, 1174, 2243, 1184 ) ) || // Kremenchuk dam
				OnBridge( p, float4( 2262, 1167, 2269, 1178 ) ) || // Kremenchuk
				OnBridge( p, float4( 2425, 1053, 2440, 1068 ) ) || // Kamianske
				OnBridge( p, float4( 2488, 1038, 2511, 1055 ) ) || // Dnipro
				OnBridge( p, float4( 2505, 1027, 2516, 1035 ) ) || // Dnipro south
				OnBridge( p, float4( 2501, 898, 2515, 917 ) ) || // Zaporizhzhia
				OnBridge( p, float4( 2252, 671, 2261, 681 ) ) || // Kakhovka
				OnBridge( p, float4( 2159, 647, 2177, 660 ) ) || // Kherson
				OnBridge( p, float4( 2403, 510, 2415, 519 ) ) || // Chonhar west
				OnBridge( p, float4( 2415, 494, 2423, 506 ) ) || // Chonhar centre
				OnBridge( p, float4( 2427, 503, 2436, 513 ) ) || // Chonhar east
				OnBridge( p, float4( 2463, 538, 2471, 550 ) ) || // Henichesk
				OnBridge( p, float4( 2710, 342, 2736, 373 ) ); // Kerch
			// Two half-length repeats per UV tile. Smooth the outline in screen pixels.
			float2 local = abs( frac( fragment.uv * float2( 1.0, 2.0 ) ) - 0.5 );
			float2 delta = float2( local.x, max( local.y - 0.16, 0.0 ) * 0.5 );
			float radius = length( delta );
			float aa = clamp( fwidth( radius ) * 0.55, 0.004, 0.055 );
			float alpha = 1.0 - smoothstep( 0.069 - aa, 0.069 + aa, radius );
			clip( covered ? -1.0 : alpha - 0.01 );
			float core = 1.0 - smoothstep( 0.049 - aa, 0.049 + aa, radius );
			float3 ink = lerp( float3( 0.20, 0.085, 0.075 ), float3( 0.82, 0.34, 0.26 ), core );
			return float4( ApplyDistanceFog( ink, fragment.world ), alpha * 0.78 );
		}
	]]
}

BlendState BlendState {
	BlendEnable = yes
	AlphaTest = no
	SourceBlend = "SRC_ALPHA"
	DestBlend = "INV_SRC_ALPHA"
}
DepthStencilState DepthStencil {
	DepthEnable = yes
}
RasterizerState RasterizerState {
	FillMode = "FILL_SOLID"
	CullMode = "CULL_BACK"
	FrontCCW = no
}
Effect strait {
	VertexShader = "VertexShader"
	PixelShader = "PixelShader"
}
